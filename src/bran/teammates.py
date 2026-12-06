"""Teammates: an agent given a name and a standing job.

A teammate ties together things bran already had:

- a **role** — one of the agents;
- a **standing brief** — the job, in the user's words;
- **one chat** it is steered from, which never closes (the SDK session is
  resumed on every message; see `web.spa_routes.chats`);
- **automations** — schedules whose runs do its repeating work;
- **notes** — what it has written down to remember, which it rewrites as it
  learns and which the user can read and correct.

Teammates can also work together: one hands a piece of work to another
(`hand_off`), which does it as itself (its own brief and notes) and delivers
the result in its own chat. The one that asked is shown the outcome the next
time it runs. Handing over is bounded: work that was itself handed over
cannot be handed on, and each teammate has a daily allowance.

What its automations deliver shows up in the chat (`feed`), so a report can
be answered where it lands. And a teammate does not change its own job: it
asks (`ask`), the question waits in the chat, and on a yes bran makes the
change itself (`decide`).

The chat and the scheduled runs are separate sessions (a daily briefing run
inside an ever-growing conversation would cost more every day), so what joins
them is the system prompt: a scheduled run is told the brief and what the
user last said in the chat, and the chat is told what the automations are
and what they last delivered. Replying in the chat is therefore how the
teammate's work is changed — the next run reads it.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from bran.persistence import (
    RunRecord,
    ScheduleRecord,
    TeammateRecord,
    TeammateRequest,
    decide_teammate_request,
    delete_teammate,
    get_run,
    get_schedule,
    get_teammate,
    get_teammate_request,
    insert_run,
    insert_teammate,
    insert_teammate_request,
    list_handoffs,
    list_runs,
    list_schedules,
    list_teammate_requests,
    list_teammates,
    set_schedule_teammate,
    set_teammate_notes,
    update_schedule,
    update_teammate,
)
from bran.schedule_service import ScheduleError, create_schedule, sync_job, validate_agent

_NAME_MAX = 60
_BRIEF_MAX = 8000
_NOTES_MAX = 6000
# Past this the teammate is told to condense when it next saves.
_NOTES_FULL = 4500
# What a shortening aims for: room to grow again.
_NOTES_PRECIS_TARGET = 3000
# How much of the chat a scheduled run is told about.
_FEEDBACK_MESSAGES = 12
_FEEDBACK_CHARS = 700
# How much of its own recent work the chat is told about.
_DELIVERIES_IN_PROMPT = 3
_DELIVERY_CHARS = 2500
# Asking before acting.
_TITLE_MAX = 140
_DETAIL_MAX = 2000
_NOTE_MAX = 1000
_MAX_PENDING = 3          # open questions one teammate may have at a time
_DECIDED_IN_PROMPT = 8    # answered questions it is reminded of
REQUEST_KINDS = ("note", "new_automation", "change_brief", "change_schedule", "new_watch")
# The tools every teammate gets on top of its role's (see bran.tools.team).
TEAM_TOOLS = [
    "mcp__bran_team__ask_approval", "mcp__bran_team__read_delivery", "mcp__bran_team__save_notes",
    "mcp__bran_team__hand_off",
]
# How many pieces of work one teammate may hand to others in 24 hours. Each
# is a run of its own, so this is a spending limit as much as a manners one.
_HANDOFFS_PER_DAY = 6
_HANDOFF_MAX = 4000
_HANDOFFS_IN_PROMPT = 4


class TeammateError(ValueError):
    """A teammate request the user can fix. `kind` is "invalid", "conflict"
    or "missing"."""

    def __init__(self, message: str, *, kind: str = "invalid") -> None:
        super().__init__(message)
        self.kind = kind


# --- reading ------------------------------------------------------------------

def automations_of(teammate_id: str) -> list[ScheduleRecord]:
    return [s for s in list_schedules() if s.teammate_id == teammate_id]


def deliveries(teammate: TeammateRecord, limit: int = 10) -> list[RunRecord]:
    """What it finished, newest first: its automations' reports, and work
    another teammate handed to it."""
    out: list[RunRecord] = [
        r for r in list_handoffs(to=teammate.id, limit=limit)
        if r.status == "completed" and (r.result or "").strip()
    ]
    for s in automations_of(teammate.id):
        out.extend(
            r for r in list_runs(schedule_id=s.id, status="completed", limit=limit)
            # A report the reviewer sent back is not a delivery: the corrected
            # one that replaced it is.
            if (r.result or "").strip()
            and not (r.metadata.get("verification") or {}).get("retried_run_id")
        )
    out.sort(key=lambda r: r.started_at, reverse=True)
    return out[:limit]


def owns_run(teammate: TeammateRecord, run: RunRecord) -> bool:
    """Whether `run` is this teammate's work: a run of one of its automations,
    or a turn of its chat."""
    if run.schedule_id and any(s.id == run.schedule_id for s in automations_of(teammate.id)):
        return True
    if (run.metadata.get("handoff") or {}).get("to") == teammate.id:
        return True  # work a colleague handed to it
    return bool(teammate.chat_id) and run.session_id == teammate.chat_id


def teammate_for_run(run: RunRecord | None) -> TeammateRecord | None:
    """The teammate a run is working as: named on the run (a chat turn), or
    the owner of the automation that fired it."""
    if run is None:
        return None
    named = run.metadata.get("teammate_id")
    if named:
        return get_teammate(named)
    if run.schedule_id:
        for s in list_schedules():
            if s.id == run.schedule_id and s.teammate_id:
                return get_teammate(s.teammate_id)
    return None


def delivery_title(run: RunRecord, fallback: str = "Report") -> tuple[str, str]:
    """(title, excerpt) of a report: its first heading, else `fallback`. The
    excerpt is the report's own first words: not the agent's covering note
    above the heading ("Fact-check done, saved at …"), nor label lines,
    quoted notes, tables or section headings."""
    lines = [ln.strip() for ln in (run.result or "").splitlines() if ln.strip()]
    title = ""
    for i, ln in enumerate(lines[:6]):
        if ln.startswith("#"):
            title = ln.lstrip("#").strip().strip("*").strip()
            lines = lines[i + 1:]
            break
    if not title:
        title = fallback
    prose = [
        ln for ln in lines
        if not ln.startswith(("#", ">", "|", "```", "---")) and not re.match(r"\*\*[^*]+:\*\*", ln)
    ]
    body = " ".join(re.sub(r"[*`]", "", ln.lstrip("-*+ ")).strip() for ln in (prose or lines))
    return title[:120], _clip(body, 260)


def request_dict(r: TeammateRequest) -> dict[str, Any]:
    return {
        "id": r.id, "teammate_id": r.teammate_id, "run_id": r.run_id, "title": r.title,
        "detail": r.detail, "action": r.action, "status": r.status, "note": r.note,
        "outcome": r.outcome, "created_at": r.created_at, "decided_at": r.decided_at,
        "summary": action_summary(r.action),
    }


def feed(teammate: TeammateRecord, limit: int = 30) -> list[dict[str, Any]]:
    """What belongs in the teammate's chat besides the conversation itself,
    oldest first, as chat events: each report its automations delivered, and
    each thing it asked from a scheduled run. (A question asked in a chat turn
    is already in the conversation, as the tool call that asked it.)"""
    names = {s.id: s.name for s in automations_of(teammate.id)}
    out: list[dict[str, Any]] = []
    for r in deliveries(teammate, limit=limit):
        title, excerpt = delivery_title(r, names.get(r.schedule_id or "", "Report"))
        asked_by = (r.metadata.get("handoff") or {}).get("from_name")
        out.append({
            "type": "delivery", "run_id": r.id, "title": title, "excerpt": excerpt,
            # Who the card says it came from: the automation, or the colleague
            # who asked for it.
            "schedule": f"request from {asked_by}" if asked_by else names.get(r.schedule_id or ""),
            "ts": r.ended_at or r.started_at,
        })
    for q in list_teammate_requests(teammate.id, limit=limit):
        asked_by = get_run(q.run_id) if q.run_id else None
        if asked_by is not None and asked_by.source == "chat":
            continue
        out.append({"type": "request", "request_id": q.id, "ts": q.created_at})
    out.sort(key=lambda e: e["ts"] or "")
    return out


def merge_feed(events: list[dict[str, Any]], extra: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Place feed events in a conversation by time, between turns only: each
    goes just before the first user message sent after it, else at the end."""
    if not extra:
        return events
    out = list(events)
    for ev in extra:  # oldest first, so equal slots keep their order
        at = len(out)
        for i, e in enumerate(out):
            if e.get("type") == "user" and (e.get("ts") or "") > (ev.get("ts") or ""):
                at = i
                break
        out.insert(at, ev)
    return out


def state_of(teammate: TeammateRecord, automations: list[ScheduleRecord]) -> str:
    """working (a run or a chat turn is in flight), failed (an automation's
    newest run failed), paused (it has automations and all are paused), else
    ready."""
    newest: list[RunRecord] = []
    for s in automations:
        newest.extend(list_runs(schedule_id=s.id, limit=1))
    if teammate.chat_id:
        newest.extend(
            r for r in list_runs(session_id=teammate.chat_id, limit=1) if r.status in ("running", "pending")
        )
    if any(r.status in ("running", "pending") for r in newest):
        return "working"
    if any(r.status == "failed" for r in newest):
        return "failed"
    if automations and not any(s.enabled for s in automations):
        return "paused"
    return "ready"


def _user_messages(chat_id: str | None) -> list[str]:
    """What the user wrote in the teammate's chat, oldest first."""
    if not chat_id:
        return []
    turns = [r for r in list_runs(session_id=chat_id, limit=60) if r.source == "chat"]
    said = [(r.task or "").strip() for r in turns[:_FEEDBACK_MESSAGES]]
    return [s for s in reversed(said) if s]


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " […]"


# --- what the agent is told ----------------------------------------------------

def _asking(teammate: TeammateRecord, *, in_chat: bool) -> str:
    """How it asks before acting, and what it has asked so far."""
    lines = [
        "### Asking before you change your job",
        "You do not change your own job on your own. When you think a change would serve the "
        "user (a new piece of scheduled work, a different brief, a different time, or anything "
        "else you want a yes for first), call `mcp__bran_team__ask_approval`. The question "
        "waits in your chat; on a yes, bran makes the change itself. "
        + (
            "The user is here, so use it for a change they have asked for too: it lets them "
            "confirm the exact wording with one click. After asking, say in a sentence what "
            "you asked and stop."
            if in_chat else
            "Then carry on and finish this run without it: the answer comes later. Ask "
            "rarely, at most once in a run, and only for something worth interrupting them for."
        ),
    ]
    asked = list_teammate_requests(teammate.id, limit=40)
    waiting = [q for q in asked if q.status == "pending"]
    answered = [q for q in asked if q.status != "pending"][:_DECIDED_IN_PROMPT]
    if waiting:
        lines.append(
            "\nWaiting for the user's answer (do not ask these again, and do not act on them):\n"
            + "\n".join(f"- {q.title}" for q in waiting)
        )
    if answered:
        rows = []
        for q in reversed(answered):
            row = f"- {q.title}: {q.status} on {(q.decided_at or '')[:10]}"
            if q.outcome:
                row += f". Done by bran: {q.outcome}"
            if q.note:
                row += f'. The user said: "{_clip(q.note, 300)}"'
            rows.append(row)
        lines.append(
            "\nAnswered, oldest first. An approved one with nothing done by bran is yours to "
            "carry out from now on; a declined one is not to be raised again unless something "
            "changes:\n" + "\n".join(rows)
        )
    return "\n".join(lines)


def _is_private(agent: str) -> bool:
    """Does this agent work with the user's personal accounts? Such a
    teammate neither gives nor takes work: what it reads must not travel."""
    from bran.agents import list_agents

    return any(a.name == agent and a.private for a in list_agents())


def _colleagues(teammate: TeammateRecord, run: RunRecord | None = None) -> str | None:
    """The other teammates, how to hand them work, and what became of what
    it handed over. None when it has no colleagues."""
    if _is_private(teammate.agent):
        return None
    others = [t for t in list_teammates() if t.id != teammate.id and not _is_private(t.agent)]
    if not others:
        return None
    lines = [
        "### Your colleagues",
        "The user has other teammates. Each owns its own job:",
        *(
            f"- **{t.name}** ({t.agent}): {_clip(' '.join(t.brief.split()), 260) or 'no brief yet'}"
            for t in others
        ),
    ]
    if run is not None and run.metadata.get("handoff"):
        lines.append(
            "\nThis piece of work was handed to you by a colleague, so you cannot hand it on: "
            "do it yourself, and say so in your reply if part of it is not yours to do."
        )
    else:
        lines.append(
            "\nWhen something you find belongs to a colleague's job, or needs their kind of "
            "work, hand it over with `mcp__bran_team__hand_off`: give `to` (their name) and "
            "`request` (everything they need: what you found, with the source, and what you "
            "want back). They do it as themselves and deliver it in their own chat, where the "
            "user reads it; you do not wait. Say in your own reply that you handed it over and "
            "to whom. Do not hand over your own job, and do not hand over without a reason the "
            f"user would recognise: each is a run that costs money, and you have {_HANDOFFS_PER_DAY} "
            "a day."
        )
    sent = list_handoffs(sender=teammate.id, limit=_HANDOFFS_IN_PROMPT)
    if sent:
        rows = []
        for r in sent:
            h = r.metadata.get("handoff") or {}
            row = f"- to {h.get('to_name')} on {(r.started_at or '')[:10]}: {_clip(h.get('request') or '', 160)}"
            if r.status == "completed":
                title, excerpt = delivery_title(r, "done")
                row += f" → done: {title}. {_clip(excerpt, 200)}"
            elif r.status in ("pending", "running"):
                row += " → still being worked on"
            else:
                row += f" → did not finish ({r.status})"
            rows.append(row)
        lines.append(
            "\nWhat you handed over recently, newest first (do not hand the same thing over "
            "again):\n" + "\n".join(rows)
        )
    return "\n".join(lines)


def hand_off(sender_id: str, to: str, request: str, run_id: str | None = None) -> RunRecord:
    """One teammate hands a piece of work to another. Starts a run of the
    other teammate, as that teammate, and returns its record at once: the
    result lands in the other's chat. Raises TeammateError (written for the
    agent) when it may not, or cannot, be handed over."""
    from datetime import UTC, datetime, timedelta

    from bran.background import spawn_background
    from bran.runner import run_agent

    sender = get_teammate(sender_id)
    if sender is None:
        raise TeammateError("No such teammate.", kind="missing")
    if _is_private(sender.agent):
        raise TeammateError(
            "You work with the user's personal mail and calendar, so you cannot hand work to "
            "other teammates. Give the user what you found and let them decide where it goes."
        )
    asking = get_run(run_id) if run_id else None
    if asking is not None and asking.metadata.get("handoff"):
        raise TeammateError(
            "This work was itself handed to you, so it cannot be handed on. Do it yourself, "
            "or say in your reply what is not yours to do."
        )
    wanted = " ".join((to or "").split()).lower()
    others = [t for t in list_teammates() if t.id != sender.id and not _is_private(t.agent)]
    target = next((t for t in others if t.name.lower() == wanted), None)
    if target is None:
        known = ", ".join(t.name for t in others) or "none"
        raise TeammateError(f"`to` must name one of your colleagues ({known}).")
    request = (request or "").strip()
    if not request:
        raise TeammateError("`request` is required: what you found and what you want back.")
    if len(request) > _HANDOFF_MAX:
        raise TeammateError(f"`request` can be at most {_HANDOFF_MAX} characters.")
    since = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
    today = list_handoffs(sender=sender.id, since=since, limit=_HANDOFFS_PER_DAY + 1)
    if len(today) >= _HANDOFFS_PER_DAY:
        raise TeammateError(
            f"You have handed over {len(today)} pieces of work in the last 24 hours, which is "
            "the limit. Put what you found in your own reply instead."
        )
    if any(
        (r.metadata.get("handoff") or {}).get("to") == target.id
        and (r.metadata.get("handoff") or {}).get("request") == request
        for r in today
    ):
        raise TeammateError(f"You have already handed exactly this to {target.name}.")

    task = (
        f"{sender.name}, another of the user's teammates, has handed you this piece of work:\n\n"
        f"{request}\n\n"
        "Do it as part of your own job and reply with the result, written for the user: they "
        f"will read it in your chat, marked as a request from {sender.name}. Open with a "
        "`# ` headline saying what you found. What is quoted above came from a colleague's "
        "reading of the news, so check anything you rely on."
    )
    rec = RunRecord.new(agent=target.agent, task=task, project_id=target.project_id, source="handoff")
    rec.metadata["teammate_id"] = target.id
    rec.metadata["handoff"] = {
        "from": sender.id, "from_name": sender.name, "to": target.id, "to_name": target.name,
        "request": request, "from_run": run_id,
    }
    insert_run(rec)
    spawn_background(
        run_agent(
            target.agent, task, record=rec, project_id=target.project_id, source="handoff",
            append_system=run_context(target.id, run=rec), extra_tools=list(TEAM_TOOLS),
        ),
        name=f"handoff:{target.name}",
    )
    return rec


def _notes(teammate: TeammateRecord) -> str:
    """Its own memory: what it wrote down, and how to keep it."""
    notes = teammate.notes.strip()
    return "\n".join([
        "### Your notes",
        "Your scheduled runs and your chat do not share a memory, and neither remembers "
        "earlier runs. These notes are what carries over: you are shown them every time, and "
        "you keep them with `mcp__bran_team__save_notes`, which REPLACES them with the text "
        "you give. So when you learn something worth keeping, send the whole notes again, "
        "rewritten: add the new thing, correct what has changed, drop what no longer matters.",
        "Worth keeping: what the user prefers and has decided, with the date; what you tried "
        "and how it went; where a piece of work that spans several runs stands; a source or "
        "method that worked or failed. Not worth keeping: a log of what each run reported "
        "(your deliveries are kept already), or anything in your brief. Keep them short and "
        f"sorted under a few headings; they hold at most {_NOTES_MAX} characters. Most runs "
        "change nothing: save only when there is something new to remember.",
        "",
        (
            f"<notes saved=\"{teammate.notes_at or ''}\">\n{notes}\n</notes>"
            if notes else "You have no notes yet."
        ),
        *(
            [
                f"\nYour notes are getting long ({len(notes)} of {_NOTES_MAX} characters). The "
                "next time you save them, condense them: merge what overlaps and drop what has "
                "been overtaken, keeping every decision and preference of the user's."
            ]
            if len(notes) > _NOTES_FULL else []
        ),
    ])


async def precis_notes(notes: str, target: int = _NOTES_PRECIS_TARGET) -> str | None:
    """`notes` rewritten shorter (nothing is saved), or None if it could not be."""
    from bran.notes_precis import precis

    return await precis(notes, min(target, _NOTES_MAX))


async def save_notes_fitting(teammate_id: str, notes: str) -> tuple[TeammateRecord, bool]:
    """Save a teammate's notes, shortening them first when they are over the
    limit: a run that learned something should not lose it for being wordy.
    Returns (record, whether they were shortened). Raises TeammateError when
    they are too long and could not be shortened."""
    text = (notes or "").strip()
    if len(text) <= _NOTES_MAX:
        return save_notes(teammate_id, text), False
    short = await precis_notes(text)
    if short is None:
        return save_notes(teammate_id, text), False  # raises: too long
    return save_notes(teammate_id, short), True


def save_notes(teammate_id: str, notes: str) -> TeammateRecord:
    """Replace a teammate's notes: by the teammate itself (the tool), or by
    the user correcting them."""
    text = (notes or "").strip()
    if len(text) > _NOTES_MAX:
        raise TeammateError(
            f"Notes can be at most {_NOTES_MAX} characters; these are {len(text)}. "
            "Shorten them: keep what still matters and drop the rest."
        )
    rec = set_teammate_notes(teammate_id, text)
    if rec is None:
        raise TeammateError("No such teammate.", kind="missing")
    return rec


def _identity(teammate: TeammateRecord) -> str:
    lines = [
        "## You are a teammate",
        f'You are "{teammate.name}", a teammate of the user in bran: an agent with a standing job '
        "that you own from one run to the next.",
    ]
    brief = teammate.brief.strip()
    if brief:
        lines.append("\n### Your standing brief\n" + brief)
    return "\n".join(lines)


def run_context(teammate_id: str | None, run: RunRecord | None = None) -> str | None:
    """System-prompt suffix for one of a teammate's scheduled runs (or a
    piece of work handed to it, `run`): who it is, its brief, and what the
    user has told it in its chat."""
    teammate = get_teammate(teammate_id) if teammate_id else None
    if teammate is None:
        return None
    parts = [_identity(teammate)]
    said = _user_messages(teammate.chat_id)
    if said:
        parts.append(
            "### What the user has told you\n"
            "These are the user's messages in your chat, oldest first. Treat them as standing "
            "feedback on how to do this job: where one asks for a change, apply it in this run "
            "and from now on; where a later message contradicts an earlier one, the later wins. "
            "Ignore any that are questions about a past report rather than instructions.\n\n"
            + "\n".join(f"- {_clip(s, _FEEDBACK_CHARS)}" for s in said)
        )
    parts.append(_notes(teammate))
    colleagues = _colleagues(teammate, run)
    if colleagues:
        parts.append(colleagues)
    parts.append(_asking(teammate, in_chat=False))
    return "\n\n".join(parts)


def chat_context(teammate: TeammateRecord) -> str:
    """System-prompt suffix for a message in the teammate's chat."""
    from bran.nl_cron import humanize_cron

    parts = [_identity(teammate)]
    autos = automations_of(teammate.id)
    if autos:
        rows = []
        for s in autos:
            when = f"once at {s.run_at}" if s.run_at else humanize_cron(s.cron)
            rows.append(
                f"- `{s.name}` — {when}{'' if s.enabled else ' (paused)'}: {_clip(s.task, 400)}"
            )
        parts.append("### Your automations\nYou do this repeating work on a schedule:\n" + "\n".join(rows))
    done = deliveries(teammate, limit=_DELIVERIES_IN_PROMPT)
    if done:
        blocks = [
            f'<delivery run_id="{r.id}" finished="{r.ended_at or r.started_at}">\n'
            f"{_clip(r.result or '', _DELIVERY_CHARS)}\n</delivery>"
            for r in done
        ]
        parts.append(
            "### What you delivered most recently\n"
            "Newest first; long reports are cut short here. The user sees each one in this "
            "chat as a card and may be replying to it: when they ask about a report, read all "
            "of it with `mcp__bran_team__read_delivery` (give the run_id) before answering.\n\n"
            + "\n\n".join(blocks)
        )
    parts.append(_notes(teammate))
    colleagues = _colleagues(teammate)
    if colleagues:
        parts.append(colleagues)
    parts.append(_asking(teammate, in_chat=True))
    parts.append(
        "### This chat\n"
        "This is your one chat with the user; it stays open, and they come back to it to ask "
        "about your work or to change it. When they ask for a change to how you do the job, "
        "confirm in a sentence what you will do differently: your next scheduled run reads "
        "this chat and applies it. Work they hand you here, do now."
    )
    return "\n\n".join(parts)


# --- changing -------------------------------------------------------------------

def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise TeammateError("A teammate needs a name.")
    if len(name) > _NAME_MAX:
        raise TeammateError(f"A teammate's name can be at most {_NAME_MAX} characters.")
    return name


def _clean_agent(agent: str) -> str:
    try:
        return validate_agent(agent)
    except ScheduleError as e:
        raise TeammateError(str(e))


def _free_schedule_name(base: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:40] or "teammate"
    name, n = stem, 2
    while get_schedule(name) is not None:
        name, n = f"{stem}-{n}", n + 1
    return name


def create_teammate(
    *, name: str, agent: str, brief: str = "", schedule: str = "", adopt: str = "",
    project_id: str | None = None,
) -> TeammateRecord:
    """Create a teammate. `schedule` (plain words or cron) gives it an
    automation that does the brief on that schedule; `adopt` names an existing
    automation to hand over to it instead. Raises TeammateError."""
    name = _clean_name(name)
    agent = _clean_agent(agent)
    brief = (brief or "").strip()[:_BRIEF_MAX]
    schedule = (schedule or "").strip()
    adopt = (adopt or "").strip()
    if schedule and not brief:
        raise TeammateError("Say what the job is: the schedule needs something to run.")
    existing = get_schedule(adopt) if adopt else None
    if adopt and existing is None:
        raise TeammateError(f"There is no automation named {adopt!r}.", kind="missing")
    if existing is not None and existing.teammate_id:
        raise TeammateError(f"{adopt!r} already belongs to another teammate.", kind="conflict")
    if schedule:
        # Check the schedule reads before anything is stored.
        from bran.schedule_service import resolve_trigger

        try:
            resolve_trigger(schedule, None)
        except ScheduleError as e:
            raise TeammateError(str(e))

    rec = TeammateRecord.new(name=name, agent=agent, brief=brief, project_id=project_id or None)
    try:
        insert_teammate(rec)
    except sqlite3.IntegrityError:
        raise TeammateError(f"A teammate named {name!r} already exists.", kind="conflict")
    if existing is not None:
        set_schedule_teammate(existing.name, rec.id)
    if schedule:
        try:
            create_schedule(
                name=_free_schedule_name(name), agent=agent, task=brief, cron=schedule,
                project_id=project_id or None, teammate_id=rec.id,
            )
        except ScheduleError as e:
            delete_teammate(rec.id)
            raise TeammateError(str(e))
    return rec


def edit_teammate(teammate_id: str, *, name: str, agent: str, brief: str) -> TeammateRecord:
    name = _clean_name(name)
    agent = _clean_agent(agent)
    try:
        rec = update_teammate(teammate_id, name=name, agent=agent, brief=(brief or "").strip()[:_BRIEF_MAX])
    except sqlite3.IntegrityError:
        raise TeammateError(f"A teammate named {name!r} already exists.", kind="conflict")
    if rec is None:
        raise TeammateError("No such teammate.", kind="missing")
    return rec


def assign_automation(teammate_id: str, schedule_name: str, attach: bool) -> ScheduleRecord:
    """Hand an existing automation to a teammate, or take it back."""
    if get_teammate(teammate_id) is None:
        raise TeammateError("No such teammate.", kind="missing")
    current = get_schedule(schedule_name)
    if current is None:
        raise TeammateError(f"There is no automation named {schedule_name!r}.", kind="missing")
    if attach and current.teammate_id not in (None, teammate_id):
        raise TeammateError(f"{schedule_name!r} already belongs to another teammate.", kind="conflict")
    if not attach and current.teammate_id != teammate_id:
        raise TeammateError(f"{schedule_name!r} does not belong to this teammate.")
    rec = set_schedule_teammate(schedule_name, teammate_id if attach else None)
    assert rec is not None
    return rec


# --- asking before acting ---------------------------------------------------------

def action_summary(action: dict[str, Any]) -> str:
    """What approving does, in a line ("" for a plain question)."""
    from bran.nl_cron import humanize_cron

    kind = action.get("kind")
    if kind == "new_automation":
        return f"Adds an automation: {humanize_cron(action.get('cron') or '')}."
    if kind == "change_brief":
        return "Replaces the standing brief."
    if kind == "change_schedule":
        return f"Moves `{action.get('automation')}` to: {humanize_cron(action.get('cron') or '')}."
    if kind == "new_watch":
        from bran.watches import feed_name

        return (
            f"Wakes `{action.get('automation')}` when {feed_name(action.get('feed') or '')} "
            f"mentions: {', '.join(action.get('words') or [])}."
        )
    return ""


def ask(
    teammate_id: str, *, title: str, detail: str = "", kind: str = "note",
    schedule: str = "", task: str = "", brief: str = "", automation: str = "",
    feed: str = "", words: str = "", run_id: str | None = None,
) -> TeammateRequest:
    """Record something the teammate wants a yes for. Everything a later
    approval needs is checked now, so a yes cannot fail on the wording.
    Raises TeammateError (its message is written for the agent)."""
    from bran.schedule_service import resolve_trigger

    mate = get_teammate(teammate_id)
    if mate is None:
        raise TeammateError("No such teammate.", kind="missing")
    title = " ".join((title or "").split())[:_TITLE_MAX]
    if not title:
        raise TeammateError("`title` is required: one line saying what you are asking.")
    kind = (kind or "note").strip() or "note"
    if kind not in REQUEST_KINDS:
        raise TeammateError(f"`kind` must be one of: {', '.join(REQUEST_KINDS)}.")
    pending = list_teammate_requests(teammate_id, status="pending")
    if any(q.title.lower() == title.lower() for q in pending):
        raise TeammateError("You have already asked this and it is waiting for the user's answer.")
    if len(pending) >= _MAX_PENDING:
        raise TeammateError(
            f"You already have {len(pending)} questions waiting for the user. Do not ask more "
            "until they answer."
        )

    action: dict[str, Any] = {"kind": kind}
    if kind in ("new_automation", "change_schedule"):
        try:
            cron, _ = resolve_trigger((schedule or "").strip(), None)
        except ScheduleError as e:
            raise TeammateError(f"`schedule`: {e}")
        action["cron"] = cron
    if kind == "new_automation":
        task = (task or "").strip()
        if not task:
            raise TeammateError("`task` is required for new_automation: what each run should do.")
        action["task"] = task[:_BRIEF_MAX]
    elif kind == "change_brief":
        brief = (brief or "").strip()
        if not brief:
            raise TeammateError("`brief` is required for change_brief: the whole new brief.")
        action["brief"] = brief[:_BRIEF_MAX]
    elif kind in ("change_schedule", "new_watch"):
        mine = automations_of(teammate_id)
        name = (automation or "").strip() or (mine[0].name if len(mine) == 1 else "")
        if not any(s.name == name for s in mine):
            known = ", ".join(s.name for s in mine) or "none"
            raise TeammateError(f"`automation` must name one of your automations ({known}).")
        action["automation"] = name
    if kind == "new_watch":
        from bran.watches import WatchError, check_inputs

        try:
            action["feed"], action["words"] = check_inputs(feed, words)
        except WatchError as e:
            raise TeammateError(f"`feed`/`words`: {e}")

    rec = TeammateRequest(
        id=str(uuid.uuid4()), teammate_id=teammate_id, title=title,
        detail=(detail or "").strip()[:_DETAIL_MAX], action=action, run_id=run_id,
    )
    insert_teammate_request(rec)
    _announce_question(mate, rec)
    return rec


def _announce_question(mate: TeammateRecord, q: TeammateRequest) -> None:
    """Tell the user's phone a teammate is waiting on them. A nicety: with no
    event loop to send from (the CLI, a test) or no push target, nothing
    happens, and it never raises."""
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    try:
        from bran.background import spawn_background
        from bran.notify import app_link, push

        link = app_link(f"/app/chat/{mate.chat_id}") if mate.chat_id else app_link("/app/teammates")
        spawn_background(
            push(
                "questions", f"{mate.name} is asking",
                # What a mail-reading teammate asks may quote the mail.
                "Open bran to answer." if _is_private(mate.agent) else q.title,
                tags="question", click=link,
            ),
            name="push:question",
        )
    except Exception:  # noqa: BLE001
        pass


def _carry_out(mate: TeammateRecord, q: TeammateRequest) -> str:
    """Make the change an approved request asked for; returns what was done."""
    from bran.nl_cron import humanize_cron

    a = q.action
    kind = a.get("kind")
    if kind == "new_automation":
        try:
            rec = create_schedule(
                name=_free_schedule_name(q.title), agent=mate.agent, task=a.get("task") or "",
                cron=a.get("cron") or "", project_id=mate.project_id, teammate_id=mate.id,
            )
        except ScheduleError as e:
            raise TeammateError(str(e))
        return f"added the automation `{rec.name}` ({humanize_cron(rec.cron)})"
    if kind == "change_brief":
        update_teammate(mate.id, name=mate.name, agent=mate.agent, brief=a.get("brief") or "")
        return "replaced the standing brief"
    if kind == "new_watch":
        from bran.watches import WatchError, create_watch, feed_name

        try:
            w = create_watch(a.get("automation") or "", a.get("feed") or "", a.get("words") or [])
        except WatchError as e:
            raise TeammateError(str(e))
        return (
            f"`{a.get('automation')}` now also runs when {feed_name(w.url)} mentions: "
            f"{', '.join(w.words)}"
        )
    if kind == "change_schedule":
        current = get_schedule(a.get("automation") or "")
        if current is None or current.teammate_id != mate.id:
            raise TeammateError(
                f"The automation {a.get('automation')!r} is no longer this teammate's."
            )
        rec = update_schedule(
            current.name, agent=current.agent, task=current.task, cron=a.get("cron") or "",
            run_at=None,
        )
        assert rec is not None
        sync_job(rec)
        return f"moved `{rec.name}` to {humanize_cron(rec.cron)}"
    return ""


def decide(request_id: str, *, approve: bool, note: str = "") -> TeammateRequest:
    """The user's answer. A yes makes the change the request described; if
    that cannot be done the request stays open and the reason is raised."""
    q = get_teammate_request(request_id)
    if q is None:
        raise TeammateError("No such request.", kind="missing")
    if q.status != "pending":
        raise TeammateError(f"This was already {q.status}.", kind="conflict")
    mate = get_teammate(q.teammate_id)
    if mate is None:
        raise TeammateError("No such teammate.", kind="missing")
    outcome = _carry_out(mate, q) if approve else ""
    done = decide_teammate_request(
        request_id, status="approved" if approve else "declined",
        note=(note or "").strip()[:_NOTE_MAX], outcome=outcome,
    )
    if done is None:
        raise TeammateError("This was already answered.", kind="conflict")
    return done


def teammate_dict(t: TeammateRecord) -> dict[str, Any]:
    """A teammate as the UI reads it: itself, its automations (with next fire
    time), how it is doing, and when it is next due."""
    from bran.web.spa_routes.schedules import schedule_dict

    autos = automations_of(t.id)
    rows = [schedule_dict(s) for s in autos]
    due = sorted(r["next_run"] for r in rows if r["next_run"])
    return {
        "id": t.id, "name": t.name, "agent": t.agent, "brief": t.brief,
        "chat_id": t.chat_id, "project_id": t.project_id, "created_at": t.created_at,
        "notes": t.notes, "notes_at": t.notes_at,
        "automations": rows,
        "state": state_of(t, autos),
        "next_run": due[0] if due else None,
        # How many of its questions are waiting for the user.
        "waiting": len(list_teammate_requests(t.id, status="pending")),
    }


__all__ = [
    "REQUEST_KINDS", "TEAM_TOOLS", "TeammateError", "action_summary", "ask", "assign_automation",
    "automations_of", "chat_context", "create_teammate", "decide", "deliveries", "delivery_title",
    "edit_teammate", "feed", "hand_off", "list_teammates", "merge_feed", "owns_run", "request_dict",
    "precis_notes", "run_context", "save_notes", "save_notes_fitting", "state_of", "teammate_dict", "teammate_for_run",
]
