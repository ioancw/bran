"""Watches: an automation woken when a news feed carries something new that
mentions one of its words. Reading and matching are plain code; these tests
pin down when a run starts and, as much, when it does not."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import bran.watches as watches
from bran.api import build_app
from bran.persistence import get_watch, list_watches, set_schedule_enabled
from bran.schedule_service import create_schedule, remove_schedule
from bran.watches import WatchError, check_all, check_watch, create_watch, matched_words, parse_feed

SAME = {"sec-fetch-site": "same-origin"}
FEED = "https://feeds.example.test/markets.rss"


def _rss(*items: tuple[str, str]) -> bytes:
    body = "".join(
        f"<item><guid>{g}</guid><title>{t}</title><link>https://example.test/{g}</link>"
        f"<description>&lt;p&gt;About {t}.&lt;/p&gt;</description></item>"
        for g, t in items
    )
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{body}</channel></rss>'.encode()


def _auto(task: str = "Brief me on FX."):
    return create_schedule(
        name=f"watch-{uuid.uuid4().hex[:8]}", agent="finance-news", task=task, cron="0 7 * * *",
    )


@pytest.fixture
def feed(monkeypatch):
    """What the feed returns on the next read."""
    state = {"xml": _rss(("a", "Dollar steady"))}

    async def fetch(url):
        if isinstance(state["xml"], Exception):
            raise state["xml"]
        return state["xml"]

    monkeypatch.setattr(watches, "_fetch", fetch)
    return state


@pytest.fixture(scope="module")
def client():
    with TestClient(build_app(enable_scheduler=False)) as c:
        yield c


def test_a_feed_is_read_as_items_and_words_match_whole():
    items = parse_feed(_rss(("a", "Yen slides as BoJ holds"), ("b", "Oil up")))
    assert [i["id"] for i in items] == ["a", "b"]
    assert items[0]["summary"] == "About Yen slides as BoJ holds." and items[0]["link"].endswith("/a")
    atom = (
        b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>e1</id><title>Gilts fall</title>'
        b'<link href="https://example.test/e1"/><summary>UK bonds.</summary></entry></feed>'
    )
    assert parse_feed(atom) == [
        {"id": "e1", "title": "Gilts fall", "summary": "UK bonds.", "link": "https://example.test/e1"}
    ]
    for bad in (b"<html><body>hello</body></html>", b"not xml", b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>'):
        with pytest.raises(ValueError):
            parse_feed(bad)

    item = {"title": "Yen slides after BoJ emergency meeting", "summary": ""}
    assert matched_words(item, ["yen", "Emergency Meeting", "gilt"]) == ["yen", "Emergency Meeting"]
    assert matched_words({"title": "Yenisei river floods", "summary": ""}, ["yen"]) == []


def test_only_news_that_is_new_wakes_the_automation_and_only_once(feed):
    auto = _auto()
    w = create_watch(auto.name, FEED, "intervention, yen")
    now = datetime.now(UTC)

    # The first read learns what is there, even when it matches.
    feed["xml"] = _rss(("a", "Yen intervention talk grows"))
    assert asyncio.run(check_watch(w, auto, now=now)) is None
    # Nothing new: nothing. New but about something else: nothing.
    assert asyncio.run(check_watch(w, auto, now=now)) is None
    feed["xml"] = _rss(("b", "Oil rises"), ("a", "Yen intervention talk grows"))
    assert asyncio.run(check_watch(w, auto, now=now)) is None

    # Two new items that match: one run, told about both and given its task.
    feed["xml"] = _rss(("d", "Japan confirms intervention"), ("c", "Yen jumps 2%"), ("b", "Oil rises"))
    task = asyncio.run(check_watch(w, auto, now=now))
    assert task.startswith("Brief me on FX.") and "## What woke you" in task
    assert "Japan confirms intervention" in task and "Yen jumps 2%" in task and "Oil rises" not in task
    assert "(mentions: intervention)" in task and "https://example.test/d" in task
    stored = get_watch(w.id)
    assert stored.last_match == "Japan confirms intervention" and stored.fired_at

    # The same items again do not fire, and a match during the rest waits…
    assert asyncio.run(check_watch(stored, auto, now=now + timedelta(minutes=5))) is None
    feed["xml"] = _rss(("e", "Yen gives back gains"), ("d", "Japan confirms intervention"))
    assert asyncio.run(check_watch(get_watch(w.id), auto, now=now + timedelta(minutes=10))) is None
    # …and is reported once the rest is over.
    late = asyncio.run(check_watch(get_watch(w.id), auto, now=now + timedelta(minutes=45)))
    assert late and "Yen gives back gains" in late and "Japan confirms" not in late


def test_a_feed_that_is_down_is_noted_and_recovers(feed):
    auto = _auto()
    w = create_watch(auto.name, FEED, "gilts")
    feed["xml"] = ValueError("HTTP 503 fetching the feed")
    assert asyncio.run(check_watch(w, auto)) is None
    assert "503" in get_watch(w.id).error and get_watch(w.id).seen == []
    feed["xml"] = _rss(("a", "Gilts fall"))
    assert asyncio.run(check_watch(get_watch(w.id), auto)) is None  # still its first real read
    assert get_watch(w.id).error == ""
    feed["xml"] = _rss(("b", "Gilts slump again"), ("a", "Gilts fall"))
    assert "Gilts slump again" in asyncio.run(check_watch(get_watch(w.id), auto))


def test_check_all_starts_the_run_and_leaves_a_paused_automation_alone(feed, monkeypatch):
    import bran.scheduler as scheduler

    fired = []

    async def fake_fire(agent, task, name, project_id, schedule_id=None, *a, **kw):
        fired.append((agent, name, schedule_id, task))

    monkeypatch.setattr(scheduler, "_fire", fake_fire)
    for w in list_watches():  # other tests' watches would read this feed too
        watches.remove_watch(w.id)
    auto, paused = _auto(), _auto()
    create_watch(auto.name, FEED, "gilts")
    create_watch(paused.name, FEED, "gilts")
    set_schedule_enabled(paused.name, False)

    async def go():
        assert await check_all() == 0  # first read
        feed["xml"] = _rss(("b", "Gilts slump"), ("a", "Dollar steady"))
        started = await check_all()
        await asyncio.sleep(0)  # let the started run begin
        return started

    assert asyncio.run(go()) == 1
    assert [(a, n, s) for a, n, s, _ in fired] == [("finance-news", auto.name, auto.id)]
    assert "Gilts slump" in fired[0][3]
    # Deleting an automation takes its watches with it.
    assert remove_schedule(auto.name) and not list_watches(auto.id)


def test_a_watch_is_made_and_removed_from_the_automation_page(client):
    auto = _auto()
    url = f"/spa/schedules/{auto.name}/watches"
    assert client.get(url, headers=SAME).json()["feeds"][0] == "Bloomberg Markets"
    made = client.post(url, headers=SAME, data={"feed": "Financial Times", "words": "BoE, bank rate ,boe"})
    assert made.status_code == 200
    assert made.json()["words"] == ["BoE", "bank rate"] and made.json()["feed"] == "Financial Times"
    assert made.json()["url"].startswith("https://www.ft.com/")
    listed = client.get("/spa/schedules", headers=SAME).json()
    assert next(s for s in listed if s["name"] == auto.name)["watches"] == 1

    for bad in ({"feed": "ft", "words": "x y"}, {"feed": FEED, "words": " , "}, {"feed": FEED, "words": "a"}):
        assert client.post(url, headers=SAME, data=bad).status_code == 400
    assert client.post("/spa/schedules/nope/watches", headers=SAME, data={"feed": FEED, "words": "x1"}).status_code == 404
    with pytest.raises(WatchError):
        for i in range(20):
            create_watch(auto.name, FEED, f"word{i}")

    assert client.delete(f"/spa/watches/{made.json()['id']}", headers=SAME).status_code == 200
    assert client.delete(f"/spa/watches/{made.json()['id']}", headers=SAME).status_code == 404


def test_a_teammate_can_ask_for_a_watch_and_a_yes_makes_it():
    from bran.teammates import TeammateError, ask, automations_of, create_teammate, decide

    t = create_teammate(
        name=f"desk-{uuid.uuid4().hex[:8]}", agent="finance-news", brief="Brief me on FX.",
        schedule="every day at 6am",
    )
    auto = automations_of(t.id)[0]
    with pytest.raises(TeammateError):
        ask(t.id, title="Watch?", kind="new_watch", feed="nowhere", words="yen")
    q = ask(t.id, title="Wake me on intervention news?", kind="new_watch",
            feed="bloomberg markets", words="intervention, yen")
    assert q.action["automation"] == auto.name and q.action["words"] == ["intervention", "yen"]
    assert not list_watches(auto.id)  # nothing until the user says yes
    done = decide(q.id, approve=True)
    assert "Bloomberg Markets" in done.outcome and "intervention, yen" in done.outcome
    assert [w.words for w in list_watches(auto.id)] == [["intervention", "yen"]]


def test_a_note_written_on_waking_is_not_taken_for_the_days_report():
    from bran.persistence import RunRecord, insert_run, utcnow_iso
    from bran.scheduler import _delta_append_system
    from bran.watches import event_task, was_woken

    auto = _auto("Write the morning briefing.")
    w = create_watch(auto.name, FEED, "intervention")

    def done(task: str, result: str) -> RunRecord:
        r = RunRecord.new(agent="finance-news", task=task, source="runner")
        r.status, r.result, r.schedule_id = "completed", result, auto.id
        r.started_at = r.ended_at = utcnow_iso()
        insert_run(r)
        return r

    done(auto.task, "# The full briefing\nRates, FX and the rest.")
    note_task = event_task(auto.task, w, [({"id": "a", "title": "Japan intervenes", "summary": "", "link": ""}, ["intervention"])])
    assert was_woken(note_task) and not was_woken(auto.task)
    done(note_task, "# Japan intervenes\nA short note.")

    # Tomorrow's briefing is compared with the last full one, not the note.
    told = _delta_append_system(auto.id)
    assert "The full briefing" in told and "A short note." not in told
    # And the agent that writes the briefing knows a woken run is not one.
    from bran.agents import get_agent

    prompt = get_agent("finance-news").system_prompt
    assert "When a watch woke you" in prompt and "Do NOT write or overwrite the briefing file" in prompt
