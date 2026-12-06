"""Filing: reports and documents saved into the user's OneDrive.

bran reaches OneDrive only through the `filer` agent (the Claude sign-in's
Microsoft 365 connector). To file something, bran copies it into its outbox
and asks the filer to upload exactly those files into a folder under the
user's chosen root (the `filing_root` setting, default `bran`). The filer is
bounded in code (bran.permissions.filing_guard_hook): it can read and upload
only what is in the outbox, and can never overwrite.

Two things are filed:

- **A run's report**, as Markdown, into `<root>/<automation or agent>`. What
  happened is kept on the run (`metadata.filed`). This is the Save button on
  a report and, when the user has switched it on (`filing_auto`), every
  report an automation or a teammate delivers: a sweep every few minutes
  files what is new, trying each once.
- **A project's files** (the documents agents save, and uploads), as they
  are, into `<root>/<folder>` (the project's name unless another is given).
  What happened is kept per file in the `filed:<project id>` setting.

Both record the same shape:

    {"status": "saving" | "saved" | "failed", "name", "folder", "url", "at", "error"}

The drive's id is learned on the first save and kept (`filing_drive_id`), so
later saves go straight to the folders.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger("bran.filing")

AGENT = "filer"
AUTO_KEY = "filing_auto"
ROOT_KEY = "filing_root"
DRIVE_KEY = "filing_drive_id"
ROOT_FOLDER = "bran"   # where things go unless the user has chosen somewhere
_ROOT_LEVELS = 5
_MAX_BYTES = 1_000_000     # the connector's limit for one upload
_TEXT_FALLBACK = 40_000    # a text file this small may be retyped if the reference fails
_PER_SWEEP = 3
_PER_BATCH = 12            # files handed to the filer in one run
_AUTO_SOURCES = ("runner", "handoff")
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_DRIVE_ID = re.compile(r"^[A-Za-z0-9!_\-]{6,80}$")
_TEXT_TYPES = (".md", ".txt", ".csv", ".json", ".html", ".htm")

_busy: set[str] = set()


class FilingError(ValueError):
    """Something that cannot be filed, or a destination that cannot be used.
    The message is for the user."""


def enabled() -> bool:
    if os.getenv("BRAN_FILING", "1") in {"0", "false", "no"}:
        return False
    from bran.agents import list_agents

    return any(a.name == AGENT for a in list_agents())


def auto() -> bool:
    from bran.persistence import get_setting

    return enabled() and get_setting(AUTO_KEY) == "1"


def set_auto(on: bool) -> None:
    from bran.persistence import set_setting

    set_setting(AUTO_KEY, "1" if on else "0")


def safe_name(text: str, limit: int = 110) -> str:
    """A file or folder name OneDrive accepts: no path characters, no
    leading or trailing dots or spaces, not too long."""
    name = " ".join(_BAD_NAME.sub(" ", text or "").split()).strip(" .")
    return name[:limit].rstrip(" .") or "Untitled"


def clean_root(path: str) -> str:
    """A folder path in the user's OneDrive as bran stores it: levels
    separated by `/`, each a plain folder name. Raises FilingError."""
    levels = [safe_name(p, 80) for p in re.split(r"[\\/]+", (path or "").strip()) if p.strip(" .")]
    if not levels:
        raise FilingError("Name the folder things should be saved in, for example Documents/bran.")
    if len(levels) > _ROOT_LEVELS:
        raise FilingError(f"The folder can be at most {_ROOT_LEVELS} levels deep.")
    return "/".join(levels)


def root() -> str:
    """Where in the user's OneDrive bran saves things."""
    from bran.persistence import get_setting

    try:
        return clean_root(get_setting(ROOT_KEY) or ROOT_FOLDER)
    except FilingError:
        return ROOT_FOLDER


def set_root(path: str) -> str:
    from bran.persistence import set_setting

    cleaned = clean_root(path)
    set_setting(ROOT_KEY, cleaned)
    return cleaned


def _drive_id() -> str:
    from bran.persistence import get_setting

    known = get_setting(DRIVE_KEY).strip()
    return known if _DRIVE_ID.match(known) else ""


# --- handing files to the filer ---------------------------------------------------

def task(folder: str, files: list[dict[str, Any]], drive_id: str = "") -> str:
    """What the filer is asked. `files`: name, path, digest, text (may it be
    retyped if the reference is refused?)."""
    rows = []
    for f in files:
        rows.append(
            f"- File name: `{f['name']}`\n"
            f"  File reference (use as contentBase64, exactly as written): "
            f"`sha256:{f['digest']}:{f['path']}`\n"
            + ("  This file is text and small: step 5 may be used for it.\n" if f.get("text") else
               "  Step 5 may NOT be used for this file.\n")
        )
    return (
        f"File {'this document' if len(files) == 1 else f'these {len(files)} documents'} into the "
        "user's OneDrive.\n\n"
        f"- Drive: {f'driveId `{drive_id}`' if drive_id else 'not yet known (see step 1)'}\n"
        f"- Folder: `{folder}`\n\n"
        + "\n".join(rows)
        + "\nFollow your steps and reply with the one JSON object."
    )


def parse(raw: str) -> dict[str, Any] | None:
    """The filer's reply: {"driveId", "files": {name: {saved, already, url, error}}}."""
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        return None
    files: dict[str, dict[str, Any]] = {}
    for f in data["files"]:
        if not isinstance(f, dict) or not isinstance(f.get("saved"), bool):
            continue
        url = str(f.get("url") or "").strip()
        files[str(f.get("name") or "")] = {
            "saved": f["saved"],
            "already": f.get("already") is True,
            # A link is shown to the user: only a web address will do.
            "url": url if url.startswith("https://") else "",
            "error": " ".join(str(f.get("error") or "").split())[:240],
        }
    drive = str(data.get("driveId") or "").strip()
    return {"driveId": drive if _DRIVE_ID.match(drive) else "", "files": files}


async def _send(folder: str, items: list[tuple[str, bytes]], parent_run_id: str | None = None) -> dict[str, dict[str, Any]]:
    """Upload `items` (name, bytes) into `folder`. Returns, per name, what to
    record. Never raises: a failure is a record."""
    from bran.permissions import outbox_dir
    from bran.persistence import set_setting, utcnow_iso
    from bran.runner import run_agent

    def record(name: str, status: str, url: str = "", error: str = "") -> dict[str, Any]:
        return {"status": status, "name": name, "folder": folder, "url": url, "at": utcnow_iso(), "error": error}

    out: dict[str, dict[str, Any]] = {}
    files: list[dict[str, Any]] = []
    box = outbox_dir() / uuid.uuid4().hex
    try:
        box.mkdir(parents=True, exist_ok=True)
        for name, data in items:
            if len(data) > _MAX_BYTES:
                out[name] = record(name, "failed", error="It is larger than OneDrive accepts in one upload (1 MB).")
                continue
            if not data:
                out[name] = record(name, "failed", error="The file is empty.")
                continue
            path = box / name
            path.write_bytes(data)
            files.append({
                "name": name, "path": path.as_posix(), "digest": hashlib.sha256(data).hexdigest(),
                "text": name.lower().endswith(_TEXT_TYPES) and len(data) <= _TEXT_FALLBACK,
            })
        if files:
            run = await run_agent(
                AGENT, task(folder, files, _drive_id()), source="filing", notify=False,
                parent_run_id=parent_run_id, max_turns=12 + 3 * len(files),
            )
            found = parse(run.result or "") if run.status == "completed" else None
            if found and found["driveId"]:
                set_setting(DRIVE_KEY, found["driveId"])
            for f in files:
                got = (found or {"files": {}})["files"].get(f["name"])
                if got and got["saved"]:
                    out[f["name"]] = record(f["name"], "saved", url=got["url"])
                else:
                    out[f["name"]] = record(
                        f["name"], "failed", error=(got or {}).get("error") or "The save did not finish.",
                    )
    except Exception:  # noqa: BLE001 — a failed save is a record, never an exception
        log.exception("filing into %s failed", folder)
        for name, _ in items:
            out.setdefault(name, record(name, "failed", error="The save did not finish."))
    finally:
        shutil.rmtree(box, ignore_errors=True)
    return out


# --- a run's report -----------------------------------------------------------------

def plan(run) -> dict[str, str]:
    """Where a run's report goes and what it is called."""
    from bran.persistence import list_schedules
    from bran.teammates import delivery_title

    group = run.agent
    if run.schedule_id:
        group = next((s.name for s in list_schedules() if s.id == run.schedule_id), group)
    title, _ = delivery_title(run, fallback=group)
    day = (run.ended_at or run.started_at or "")[:10]
    return {
        "folder": f"{root()}/{safe_name(group, 80)}",
        "name": f"{day} {safe_name(title)}.md",
    }


def _mark(run_id: str, filed: dict[str, Any]) -> None:
    from bran.persistence import get_run, update_run

    run = get_run(run_id)
    if run is not None:
        run.metadata["filed"] = filed
        update_run(run)


def status_of(run) -> dict[str, Any] | None:
    filed = run.metadata.get("filed")
    return filed if isinstance(filed, dict) else None


async def file_run(run_id: str) -> dict[str, Any]:
    """Save one run's report to OneDrive. Returns what is recorded on it."""
    from bran.agents import list_agents
    from bran.persistence import get_run, utcnow_iso

    run = get_run(run_id)
    if run is None:
        return {"status": "failed", "error": "There is no such report."}
    text = (run.result or "").strip()
    if run.status != "completed" or not text:
        return {"status": "failed", "error": "This run has no report to save."}
    if any(a.name == run.agent and a.private for a in list_agents()):
        # Mail and calendar stay where they are.
        return {"status": "failed", "error": "Reports about your mail and calendar are not filed."}
    if not enabled():
        return {"status": "failed", "error": "Saving to OneDrive is not set up on this server."}
    if run_id in _busy:
        return status_of(run) or {"status": "saving"}
    where = plan(run)
    _busy.add(run_id)
    _mark(run_id, {"status": "saving", **where, "at": utcnow_iso(), "url": "", "error": ""})
    try:
        done = await _send(where["folder"], [(where["name"], (text + "\n").encode("utf-8"))], run_id)
        filed = done[where["name"]]
    finally:
        _busy.discard(run_id)
    _mark(run_id, filed)
    return filed


def waiting(limit: int = _PER_SWEEP) -> list[str]:
    """Reports the auto-filer has not tried yet: delivered by an automation
    or handed between teammates in the last two days."""
    from bran.agents import list_agents
    from bran.persistence import list_runs

    private = {a.name for a in list_agents() if a.private}
    since = (datetime.now(UTC) - timedelta(hours=48)).isoformat()
    out: list[str] = []
    for r in list_runs(status="completed", limit=80, exclude_chats=True, exclude_subagents=True):
        if r.started_at < since:
            break
        if r.source not in _AUTO_SOURCES or r.agent in private or not (r.result or "").strip():
            continue
        if status_of(r) or (r.metadata.get("verification") or {}).get("retried_run_id"):
            continue  # tried already, or replaced by a corrected report
        out.append(r.id)
    return list(reversed(out))[:limit]  # oldest first


async def sweep() -> int:
    """File what is waiting, a few at a time. Returns how many were saved."""
    if not auto():
        return 0
    saved = 0
    for run_id in waiting():
        filed = await file_run(run_id)
        saved += filed.get("status") == "saved"
    return saved


# --- a project's files ----------------------------------------------------------------

def _project_key(project_id: str) -> str:
    return f"filed:{project_id}"


def project_filed(project_id: str) -> dict[str, dict[str, Any]]:
    """What has been filed from a project, by file name."""
    from bran.persistence import get_setting

    try:
        data = json.loads(get_setting(_project_key(project_id)) or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _record_project(project_id: str, changes: dict[str, dict[str, Any]]) -> None:
    from bran.persistence import set_setting

    kept = project_filed(project_id)
    kept.update(changes)
    set_setting(_project_key(project_id), json.dumps(kept))


def project_plan(project_id: str, names: list[str] | None, folder: str = "") -> tuple[str, list[Path]]:
    """(folder, files) for saving a project's files: all of them, or those
    named. The folder is under the user's root: the project's name unless
    one is given. Raises FilingError."""
    from bran.persistence import get_project
    from bran.project_files import files_dir

    project = get_project(project_id)
    if project is None:
        raise FilingError("There is no such project.")
    if not enabled():
        raise FilingError("Saving to OneDrive is not set up on this server.")
    directory = files_dir(project_id)
    have = {p.name: p for p in directory.iterdir() if p.is_file()} if directory.is_dir() else {}
    if names:
        missing = [n for n in names if n not in have]
        if missing:
            raise FilingError(
                "No such file in this project: " + ", ".join(missing[:5])
                + ". The project's files are: " + (", ".join(sorted(have)[:40]) or "none") + "."
            )
        chosen = [have[n] for n in dict.fromkeys(names)]
    else:
        chosen = [have[n] for n in sorted(have)]
    if not chosen:
        raise FilingError("This project has no files to save.")
    sub = clean_root(folder) if (folder or "").strip() else safe_name(project.name, 80)
    return f"{root()}/{sub}", chosen


async def file_project_files(project_id: str, names: list[str] | None, folder: str = "") -> dict[str, dict[str, Any]]:
    """Save a project's files to OneDrive, a batch at a time. Returns what is
    recorded for each. Raises FilingError before anything is sent."""
    from bran.persistence import utcnow_iso

    where, chosen = project_plan(project_id, names, folder)
    key = f"project:{project_id}"
    if key in _busy:
        raise FilingError("This project's files are already being saved. Give it a few minutes.")
    _busy.add(key)
    _record_project(project_id, {
        p.name: {"status": "saving", "name": p.name, "folder": where, "url": "", "at": utcnow_iso(), "error": ""}
        for p in chosen
    })
    done: dict[str, dict[str, Any]] = {}
    try:
        for i in range(0, len(chosen), _PER_BATCH):
            batch = chosen[i:i + _PER_BATCH]
            got = await _send(where, [(p.name, p.read_bytes()) for p in batch])
            done.update(got)
            _record_project(project_id, got)
    finally:
        _busy.discard(key)
        # Anything still marked as saving did not get an answer.
        stuck = {
            n: {**f, "status": "failed", "error": "The save did not finish."}
            for n, f in project_filed(project_id).items()
            if f.get("status") == "saving" and n in {p.name for p in chosen} and n not in done
        }
        if stuck:
            _record_project(project_id, stuck)
    return done


__all__ = [
    "AGENT", "FilingError", "auto", "clean_root", "enabled", "file_project_files", "file_run",
    "parse", "plan", "project_filed", "project_plan", "root", "safe_name", "set_auto", "set_root",
    "status_of", "sweep", "task", "waiting",
]
