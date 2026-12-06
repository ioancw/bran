"""Filing: a finished report saved into the user's OneDrive.

bran reaches OneDrive only through the `filer` agent (the Claude sign-in's
Microsoft 365 connector). To file a run's report, bran writes it to a file in
its outbox, and asks the filer to upload exactly that file into
`bran/<group>` (the group is the automation's or the agent's name). The
filer is bounded in code (bran.permissions.filing_guard_hook): it can read
and upload only what is in the outbox, and can never overwrite.

What happened is kept on the run (`metadata.filed`):

    {"status": "saving" | "saved" | "failed", "name", "folder", "url", "at", "error"}

Filing happens when the user presses Save on a report, and, when they have
switched it on (the `filing_auto` setting), for every report an automation
or a teammate delivers: a sweep every few minutes files what is new. A
report is tried once; a failure is shown on it and can be retried by hand.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
from datetime import UTC, datetime, timedelta
from typing import Any

log = logging.getLogger("bran.filing")

AGENT = "filer"
AUTO_KEY = "filing_auto"
ROOT_KEY = "filing_root"
ROOT_FOLDER = "bran"   # where reports go unless the user has chosen somewhere
_ROOT_LEVELS = 5
_MAX_BYTES = 1_000_000
_PER_SWEEP = 3
_AUTO_SOURCES = ("runner", "handoff")
_BAD_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

_busy: set[str] = set()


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


class FilingError(ValueError):
    """A destination that cannot be used. The message is for the user."""


def clean_root(path: str) -> str:
    """A folder path in the user's OneDrive as bran stores it: levels
    separated by `/`, each a plain folder name. Raises FilingError."""
    levels = [safe_name(p, 80) for p in re.split(r"[\\/]+", (path or "").strip()) if p.strip(" .")]
    if not levels:
        raise FilingError("Name the folder reports should be saved in, for example Documents/bran.")
    if len(levels) > _ROOT_LEVELS:
        raise FilingError(f"The folder can be at most {_ROOT_LEVELS} levels deep.")
    return "/".join(levels)


def root() -> str:
    """Where in the user's OneDrive reports are saved."""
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


def task(path: str, digest: str, name: str, folder: str) -> str:
    return (
        "File this document into the user's OneDrive.\n\n"
        f"- Folder: `{folder}`\n"
        f"- File name: `{name}`\n"
        f"- File reference (use as contentBase64, exactly as written): `sha256:{digest}:{path}`\n"
        "- The file is text (Markdown, UTF-8).\n\n"
        "Follow your steps and reply with the one JSON object."
    )


def parse(raw: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("saved"), bool):
        return None
    url = str(data.get("url") or "").strip()
    return {
        "saved": data["saved"],
        "already": data.get("already") is True,
        # A link is shown to the user: only a web address will do.
        "url": url if url.startswith("https://") else "",
        "error": " ".join(str(data.get("error") or "").split())[:240],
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
    from bran.permissions import outbox_dir
    from bran.persistence import get_run, utcnow_iso
    from bran.runner import run_agent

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
    data = (text + "\n").encode("utf-8")
    where = plan(run)
    if len(data) > _MAX_BYTES:
        filed = {"status": "failed", **where, "at": utcnow_iso(), "url": "",
                 "error": "The report is larger than OneDrive accepts in one upload (1 MB)."}
        _mark(run_id, filed)
        return filed

    _busy.add(run_id)
    box = outbox_dir() / run_id
    _mark(run_id, {"status": "saving", **where, "at": utcnow_iso(), "url": "", "error": ""})
    try:
        box.mkdir(parents=True, exist_ok=True)
        path = box / where["name"]
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        record = await run_agent(
            AGENT, task(path.as_posix(), digest, where["name"], where["folder"]),
            source="filing", notify=False, parent_run_id=run_id,
        )
        found = parse(record.result or "") if record.status == "completed" else None
        if found and found["saved"]:
            filed = {"status": "saved", **where, "at": utcnow_iso(), "url": found["url"], "error": ""}
        else:
            filed = {
                "status": "failed", **where, "at": utcnow_iso(), "url": "",
                "error": (found or {}).get("error") or "The save did not finish.",
            }
    except Exception:  # noqa: BLE001 — a failed save is reported on the run, never raised
        log.exception("filing run %s failed", run_id)
        filed = {"status": "failed", **where, "at": utcnow_iso(), "url": "",
                 "error": "The save did not finish."}
    finally:
        _busy.discard(run_id)
        shutil.rmtree(box, ignore_errors=True)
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


__all__ = [
    "AGENT", "FilingError", "auto", "clean_root", "enabled", "file_run", "parse", "plan", "root",
    "safe_name", "set_auto", "set_root", "status_of", "sweep", "task", "waiting",
]
