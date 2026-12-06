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


@pytest.fixture(scope="module")
def client():
    with TestClient(build_app(enable_scheduler=False)) as c:
        yield c


def test_every_other_agent_has_the_personal_accounts_taken_away():
    for agent in list_agents():
        if agent.private:
            continue
        opts = build_options_for(agent)
        assert {GMAIL, CAL, DRIVE} <= set(opts.disallowed_tools), agent.name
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
    # Nothing that sends, deletes or changes; no web, no files, no shell, no Drive.
    assert set(PERSONAL_NEVER) <= denied and not set(PERSONAL_NEVER) & allowed
    assert DRIVE in denied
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
