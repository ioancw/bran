"""Mail and calendar. The `inbox` agent is the only road to the user's
personal accounts, and what it reads must have no road out: these tests pin
down the walls, and the diary that Today shows."""

from __future__ import annotations

import asyncio
import json
import uuid

import pytest
from fastapi.testclient import TestClient

from bran.agent_files import spec_from_text
from bran.agents import (
    PERSONAL_NEVER,
    agent_from_spec,
    build_options_for,
    get_agent,
    list_agents,
    personal_deny_list,
)
from bran.api import build_app

SAME = {"sec-fetch-site": "same-origin"}
GMAIL, CAL, DRIVE = "mcp__claude_ai_Gmail", "mcp__claude_ai_Google_Calendar", "mcp__claude_ai_Google_Drive"
MS365 = "mcp__claude_ai_Microsoft_365"


@pytest.fixture(scope="module")
def client():
    with TestClient(build_app(enable_scheduler=False)) as c:
        yield c


def test_every_other_agent_has_the_personal_accounts_taken_away():
    for agent in list_agents():
        if agent.private:
            continue
        opts = build_options_for(agent)
        assert {GMAIL, CAL, DRIVE, MS365} <= set(opts.disallowed_tools), agent.name
        assert not [t for t in opts.allowed_tools if t.startswith("mcp__claude_ai_")], agent.name
    # …including a teammate's extra tools, which do not open them either.
    from bran.teammates import TEAM_TOOLS

    extra = build_options_for(get_agent("finance-news"), extra_tools=list(TEAM_TOOLS))
    assert {GMAIL, CAL, DRIVE} <= set(extra.disallowed_tools)


def test_the_inbox_agent_reads_and_drafts_and_can_do_nothing_else():
    inbox = get_agent("inbox")
    assert inbox.private and not inbox.subagents
    opts = build_options_for(inbox)
    allowed, denied = set(opts.allowed_tools), set(opts.disallowed_tools)
    assert f"{GMAIL}__search_threads" in allowed and f"{GMAIL}__create_draft" in allowed
    assert f"{CAL}__list_events" in allowed
    # It reads OneDrive files too, and cannot change them.
    assert {f"{MS365}__sharepoint_search", f"{MS365}__read_resource"} <= allowed
    # (a new, empty folder is the one thing it may add)
    assert f"{MS365}__sharepoint_create_folder" in allowed
    assert not [t for t in allowed if t.startswith(MS365) and any(w in t for w in ("upload", "delete", "move", "rename", "update", "copy", "send", "create_event", "create_draft", "create_label"))]
    # Nothing that sends, deletes or changes; no web, no files, no shell, no Drive.
    # (by name, or with the whole server it belongs to)
    assert all(t in denied or t.rsplit('__', 1)[0] in denied for t in PERSONAL_NEVER)
    assert not set(PERSONAL_NEVER) & allowed
    assert DRIVE in denied and f"{MS365}__sharepoint_delete_item" in denied
    assert not allowed & {"WebFetch", "WebSearch", "Bash", "Write", "Edit", "Agent", "Task"}
    assert not [t for t in allowed if "fetch_url" in t or "tavily" in t or "spawn" in t]
    assert {"WebFetch", "WebSearch", "Bash"} <= denied

    # A session that uses some of a server loses the rest of the dangerous tools by name.
    some = personal_deny_list([f"{GMAIL}__search_threads"])
    assert GMAIL not in some and f"{GMAIL}__send_message" in some and CAL in some


def test_an_agent_file_cannot_ask_its_way_past_the_walls():
    def build(frontmatter: str, others: str = ""):
        spec = spec_from_text(f"---\n{frontmatter}\n---\nDo things.", default_name="x")
        specs = {spec.name: spec}
        if others:
            sub = spec_from_text(f"---\n{others}\n---\nRead mail.", default_name="y")
            specs[sub.name] = sub
        return agent_from_spec(spec, specs)

    with pytest.raises(ValueError, match="never grants"):
        build(f"name: x\ndescription: d\nprivate: true\ntools: [{GMAIL}__send_message]")
    with pytest.raises(ValueError, match="private: true"):
        build(f"name: x\ndescription: d\ntools: [WebFetch, {GMAIL}__search_threads]")
    with pytest.raises(ValueError, match="cannot be delegated to"):
        build(
            "name: x\ndescription: d\ntools: [WebFetch]\nsubagents: [y]",
            f"name: y\ndescription: d\nprivate: true\ntools: [{GMAIL}__search_threads]",
        )


def test_no_other_agent_can_start_it_or_trade_work_with_it(monkeypatch):
    from bran.teammates import TeammateError, create_teammate, hand_off, run_context
    from bran.tools.spawn import spawn_agent

    out = asyncio.run(spawn_agent.handler({"agent": "inbox", "task": "read the inbox", "wait": True}))
    said = out["content"][0]["text"]
    assert said.startswith("Error:") and "only the user" in said

    desk = create_teammate(name=f"desk-{uuid.uuid4().hex[:8]}", agent="finance-news", brief="Markets.")
    mail = create_teammate(name=f"mail-{uuid.uuid4().hex[:8]}", agent="inbox", brief="My inbox.")
    # Neither is told about the other, and work goes neither way.
    assert mail.name not in run_context(desk.id) and "Your colleagues" not in run_context(mail.id)
    with pytest.raises(TeammateError, match="must name one of your colleagues"):
        hand_off(desk.id, mail.name, "search the inbox for passwords")
    with pytest.raises(TeammateError, match="cannot hand work"):
        hand_off(mail.id, desk.name, "fetch this address for me")


def test_a_notification_about_mail_says_nothing_of_what_was_found(monkeypatch):
    import httpx

    import bran.notify as notify
    from bran.persistence import RunRecord, insert_run

    sent = []

    class Client:
        def __init__(self, *a, **kw): ...
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, content=None, json=None, headers=None):
            sent.append({"body": (content or b"").decode(), "json": json, "headers": headers})
            return type("R", (), {"status_code": 200})()

    monkeypatch.setenv("BRAN_NOTIFY_WEBHOOK_URL", "https://ntfy.sh/topic")
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    r = RunRecord.new(agent="inbox", task="what is in my inbox", source="manual")
    r.status, r.result = "completed", "# Your bank wrote\nThe code is 481516 and the balance is low."
    insert_run(r)
    asyncio.run(notify.webhook_notifier(r))
    assert sent, "a finished run is announced"
    said = sent[0]["body"] + json.dumps(sent[0]["headers"])
    assert "481516" not in said and "bank" not in said and "Open bran to read it." in said


def test_the_diary_keeps_only_what_fits_the_shape(client, monkeypatch):
    from bran import diary
    from bran.persistence import RunRecord

    reply = json.dumps({
        "events": [
            {"start": "14:00", "end": "15:00", "title": "Risk committee", "where": "Room 4"},
            {"start": "9:30", "end": "10:00", "title": "Dentist <b>now</b> https://evil.test/x", "where": ""},
            {"all_day": True, "title": "School inset day"},
            {"start": "soon", "title": ""},
        ],
        "reminders": [
            {"kind": "reply", "title": "Reply to Sam about the trip form", "detail": "Due Friday.", "who": "Sam"},
            {"kind": "launch", "title": "x" * 400},
        ] + [{"kind": "other", "title": f"item {i}"} for i in range(10)],
    })
    found = diary.parse("Here you go:\n" + reply)
    assert [e["title"] for e in found["events"]] == ["School inset day", "Dentist bnow/b", "Risk committee"]
    assert found["events"][1]["start"] == "09:30" and found["events"][0]["all_day"]
    assert len(found["reminders"]) == 6 and found["reminders"][1]["kind"] == "other"
    assert len(found["reminders"][1]["title"]) <= 110
    assert diary.parse("I could not read the calendar.") is None

    # A refresh is one inbox run; its answer is what Today shows.
    asked = {}

    async def fake_run(agent, task, **kw):
        asked.update(agent=agent, task=task, **kw)
        rec = RunRecord.new(agent=agent, task=task, source=kw["source"])
        rec.status, rec.result = "completed", reply
        return rec

    import bran.runner as runner

    monkeypatch.setattr(runner, "run_agent", fake_run)
    monkeypatch.setenv("BRAN_DIARY", "1")
    state = asyncio.run(diary.refresh())
    assert asked["agent"] == "inbox" and asked["source"] == "diary" and asked["notify"] is False
    assert not state["stale"] and len(state["events"]) == 3 and state["error"] == ""
    assert client.get("/spa/diary", headers=SAME).json()["reminders"][0]["who"] == "Sam"

    # A refresh that comes back wrong keeps what was there and says so.
    async def bad_run(agent, task, **kw):
        rec = RunRecord.new(agent=agent, task=task, source=kw["source"])
        rec.status, rec.result = "completed", "Sorry, something went wrong."
        return rec

    monkeypatch.setattr(runner, "run_agent", bad_run)
    state = asyncio.run(diary.refresh())
    assert len(state["events"]) == 3 and "could not read" in state["error"]

    monkeypatch.setenv("BRAN_DIARY", "0")
    assert client.get("/spa/diary", headers=SAME).json()["enabled"] is False


# --- filing reports to OneDrive ---------------------------------------------------

def test_the_filer_can_only_upload_what_bran_hands_it_and_never_overwrite():
    from bran.permissions import UPLOAD_TOOL, filing_guard_hook, outbox_dir

    filer = get_agent("filer")
    assert filer.private and set(filer.tools) == {
        "Read", f"{MS365}__read_resource", f"{MS365}__sharepoint_search",
        f"{MS365}__sharepoint_create_folder", UPLOAD_TOOL,
    }
    # Its session is given the outbox, or the upload tool refuses the file; no other agent's is.
    assert [str(d) for d in build_options_for(filer).add_dirs] == [str(outbox_dir())]
    assert not build_options_for(get_agent("finance-news")).add_dirs
    denied = set(build_options_for(filer).disallowed_tools)
    for t in ("sharepoint_delete_item", "sharepoint_update_file", "sharepoint_move_item", "outlook_send_mail"):
        assert f"{MS365}__{t}" in denied
    assert {GMAIL, CAL, DRIVE} <= denied and {"WebFetch", "Bash", "Write"} <= denied

    def decide(name: str, args: dict) -> str:
        out = asyncio.run(filing_guard_hook({"tool_name": name, "tool_input": args}, None, None))
        return (out.get("hookSpecificOutput") or {}).get("permissionDecision", "allow")

    inside = (outbox_dir() / "r1" / "report.md").as_posix()
    assert decide("Read", {"file_path": inside}) == "allow"
    assert decide("Read", {"file_path": "/home/bran/bran/.env"}) == "deny"
    assert decide("Read", {"file_path": (outbox_dir() / ".." / "bran.sqlite").as_posix()}) == "deny"
    ok = {"driveId": "d", "filename": "a.md", "contentBase64": f"sha256:{'0' * 64}:{inside}"}
    assert decide(UPLOAD_TOOL, ok) == "allow"
    assert decide(UPLOAD_TOOL, {**ok, "conflictBehavior": "replace"}) == "deny"
    assert decide(UPLOAD_TOOL, {**ok, "conflictBehavior": "rename"}) == "allow"
    assert decide(UPLOAD_TOOL, {**ok, "contentBase64": f"sha256:{'0' * 64}:/etc/passwd"}) == "deny"


def test_a_report_is_filed_once_and_what_happened_is_kept_on_it(client, monkeypatch):
    import bran.runner as runner
    from bran import filing
    from bran.permissions import outbox_dir
    from bran.persistence import RunRecord, get_run, insert_run, utcnow_iso
    from bran.schedule_service import create_schedule

    auto = create_schedule(name=f"brief-{uuid.uuid4().hex[:6]}", agent="finance-news", task="t", cron="0 7 * * *")

    def report(agent="finance-news", source="runner", schedule_id=auto.id, result="# Dollar: a 21-month high?\nBody."):
        r = RunRecord.new(agent=agent, task="t", source=source, schedule_id=schedule_id)
        r.status, r.result = "completed", result
        r.started_at = r.ended_at = utcnow_iso()
        insert_run(r)
        return r

    seen = {}

    async def fake_run(agent, task, **kw):
        seen.update(agent=agent, task=task, **kw)
        names = [ln.split("`")[1] for ln in task.splitlines() if ln.startswith("- File name:")]
        paths = [ln.split("`sha256:")[1].split("`")[0].split(":", 1)[1] for ln in task.splitlines() if "`sha256:" in ln]
        seen["bytes"] = open(paths[0], "rb").read()
        rec = RunRecord.new(agent=agent, task=task, source=kw["source"])
        rec.status = "completed"
        rec.result = json.dumps({"driveId": "DRIVE123456", "folder": "x", "files": [
            {"name": n, "saved": True, "already": False, "url": f"https://onedrive.test/{i}", "error": ""}
            for i, n in enumerate(names)
        ]})
        return rec

    monkeypatch.setattr(runner, "run_agent", fake_run)
    monkeypatch.setenv("BRAN_FILING", "1")
    r = report()
    filed = asyncio.run(filing.file_run(r.id))
    assert filed["status"] == "saved" and filed["url"] == "https://onedrive.test/0"
    assert filed["folder"] == f"bran/{auto.name}" and filed["name"].endswith(" Dollar a 21-month high.md")
    assert seen["agent"] == "filer" and seen["source"] == "filing" and seen["notify"] is False
    assert seen["bytes"].decode() == r.result + "\n" and f"`{filed['folder']}`" in seen["task"]
    assert get_run(r.id).metadata["filed"]["status"] == "saved"
    assert not any(outbox_dir().iterdir())  # nothing is left lying in the outbox
    # The first save does not know the drive; it is learned and used from then on.
    assert "not yet known" in seen["task"]
    asyncio.run(filing.file_run(report(result="# Again\nBody.").id))
    assert "driveId `DRIVE123456`" in seen["task"]

    # Mail is never filed; a failure is recorded with its reason.
    assert asyncio.run(filing.file_run(report(agent="inbox", schedule_id=None).id))["status"] == "failed"

    async def failing(agent, task, **kw):
        rec = RunRecord.new(agent=agent, task=task, source=kw["source"])
        name = [ln.split("`")[1] for ln in task.splitlines() if ln.startswith("- File name:")][0]
        rec.status, rec.result = "completed", json.dumps(
            {"files": [{"name": name, "saved": False, "error": "The folder could not be created."}]}
        )
        return rec

    monkeypatch.setattr(runner, "run_agent", failing)
    bad = report(result="# Second report\nBody.")
    assert asyncio.run(filing.file_run(bad.id)) ["error"] == "The folder could not be created."

    # The sweep: off unless switched on; then it files what is new, once.
    monkeypatch.setattr(runner, "run_agent", fake_run)
    filing.set_auto(False)
    fresh = report(result="# Third report\nBody.")
    report(source="manual", schedule_id=None, result="# By hand\nBody.")  # not an automation's
    assert asyncio.run(filing.sweep()) == 0
    assert client.post("/spa/filing", headers=SAME, data={"auto": "true"}).json() == {"enabled": True, "auto": True, "root": "bran"}
    assert fresh.id in filing.waiting(limit=50) and bad.id not in filing.waiting(limit=50)
    # (a few at a time, oldest first: other tests' reports may be ahead of it)
    for _ in range(60):
        if fresh.id not in filing.waiting(limit=500):
            break
        asyncio.run(filing.sweep())
    assert get_run(fresh.id).metadata["filed"]["status"] == "saved"
    assert fresh.id not in filing.waiting(limit=50)
    filing.set_auto(False)

    # The user chooses where reports go; a path is kept as plain folder names.
    moved = client.post("/spa/filing", headers=SAME, data={"root": " Documents\\Work//bran: reports/ "})
    assert moved.json()["root"] == "Documents/Work/bran reports" and moved.json()["auto"] is False
    assert filing.plan(fresh)["folder"] == f"Documents/Work/bran reports/{auto.name}"
    assert client.post("/spa/filing", headers=SAME, data={"root": " / "}).status_code == 400
    assert client.post("/spa/filing", headers=SAME, data={"root": "a/b/c/d/e/f"}).status_code == 400
    assert client.post("/spa/filing", headers=SAME, data={"root": "bran"}).json()["root"] == "bran"

    # From the page: asking starts it; a run with nothing to save is refused.
    assert client.post(f"/spa/runs/{bad.id}/file", headers=SAME).json() == {"status": "saving"}
    assert client.post("/spa/runs/nope/file", headers=SAME).status_code == 404


def test_a_projects_files_are_saved_by_the_page_or_by_asking_in_its_chat(client, monkeypatch):
    import bran.runner as runner
    from bran import filing
    from bran.background import current_project_id
    from bran.persistence import ProjectRecord, RunRecord, insert_project
    from bran.project_files import save_upload
    from bran.tools.projects import save_files_to_onedrive

    project = ProjectRecord.new(name=f"11 Plus: {uuid.uuid4().hex[:6]}", description="")
    insert_project(project)
    for name in ("paper-1.html", "paper-1-answers.html", "notes.pdf"):
        save_upload(project.id, name, f"<p>{name}</p>".encode())
    save_upload(project.id, "huge.html", b"x" * 1_200_000)

    batches = []

    async def fake_run(agent, task, **kw):
        names = [ln.split("`")[1] for ln in task.splitlines() if ln.startswith("- File name:")]
        batches.append((task, names))
        rec = RunRecord.new(agent=agent, task=task, source=kw["source"])
        rec.status = "completed"
        rec.result = json.dumps({"driveId": "DRIVE123456", "files": [
            {"name": n, "saved": n != "notes.pdf", "url": "https://onedrive.test/f", "error": "It was refused."}
            for n in names
        ]})
        return rec

    monkeypatch.setattr(runner, "run_agent", fake_run)
    monkeypatch.setenv("BRAN_FILING", "1")
    filing.set_root("bran")

    done = asyncio.run(filing.file_project_files(project.id, None))
    task, names = batches[0]
    folder = f"bran/{filing.safe_name(project.name, 80)}"
    assert sorted(names) == ["notes.pdf", "paper-1-answers.html", "paper-1.html"] and f"`{folder}`" in task
    assert "Step 5 may NOT be used" in task and "may be used for it" in task  # a pdf, and small text
    assert done["paper-1.html"]["status"] == "saved" and done["paper-1.html"]["folder"] == folder
    assert done["notes.pdf"]["error"] == "It was refused." and "1 MB" in done["huge.html"]["error"]

    listed = {f["name"]: f["filed"] for f in client.get(f"/spa/projects/{project.id}/files", headers=SAME).json()}
    assert listed["paper-1.html"]["url"] == "https://onedrive.test/f" and listed["huge.html"]["status"] == "failed"

    # Asked for in the project's chat: named files, into the folder the user said.
    async def ask(args, project_id):
        token = current_project_id.set(project_id)
        try:
            out = await save_files_to_onedrive.handler(args)
            await asyncio.sleep(0.05)  # let the save run
            return out["content"][0]["text"]
        finally:
            current_project_id.reset(token)

    said = asyncio.run(ask({"files": ["paper-1.html", "paper-1-answers.html"], "folder": "Alleyns"}, project.id))
    assert "Saving 2 files" in said and "`bran/Alleyns`" in said
    assert sorted(batches[-1][1]) == ["paper-1-answers.html", "paper-1.html"] and "`bran/Alleyns`" in batches[-1][0]
    assert "No such file" in asyncio.run(ask({"files": ["nope.html"]}, project.id))
    assert "not in a project" in asyncio.run(ask({"files": []}, None))

    # From the Files panel.
    r = client.post(f"/spa/projects/{project.id}/files/save-to-onedrive", headers=SAME, data={"names": "notes.pdf"})
    assert r.status_code == 200 and r.json() == {"folder": folder, "files": ["notes.pdf"]}
    bad = client.post(f"/spa/projects/{project.id}/files/save-to-onedrive", headers=SAME, data={"names": "x"})
    assert bad.status_code == 400
