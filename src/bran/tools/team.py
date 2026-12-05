"""The tools every teammate gets on top of its role's own.

Exposed as the `bran_team` MCP server; tools become `mcp__bran_team__<name>`.
They are added to a run only when it is working as a teammate (a turn of its
chat, or one of its automations): see `bran.teammates.TEAM_TOOLS`.

- ask_approval: ask the user before changing the job. Nothing happens until
  the user answers in the teammate's chat; on a yes, bran makes the change.
- read_delivery: the whole of a report the teammate delivered earlier.
- save_notes: replace the teammate's own notes, its memory between runs.
- hand_off: give a piece of work to another teammate.
"""

from __future__ import annotations

from typing import Any

from claude_agent_sdk import create_sdk_mcp_server, tool

from bran.background import current_run_id


def _ok(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def _err(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": "Error: " + text}], "is_error": True}


def _me():
    """(teammate, run) for the run this tool was called from."""
    from bran.persistence import get_run
    from bran.teammates import teammate_for_run

    run_id = current_run_id.get()
    run = get_run(run_id) if run_id else None
    return teammate_for_run(run), run


@tool(
    "ask_approval",
    (
        "Ask the user for a yes before you change your own job. The question appears in "
        "your chat with Approve and Decline; NOTHING changes until they answer, and on a "
        "yes bran makes the change itself. `title` is the question in one line; `detail` "
        "says why, in two or three sentences. `kind` says what a yes does:\n"
        "- note (default): nothing is changed for you. Use it for anything else you want "
        "a go-ahead for; once approved, you carry it out yourself from then on.\n"
        "- new_automation: adds a scheduled job of yours. Give `schedule` (plain words "
        "like 'every Friday at 4pm', or cron) and `task` (the full instructions for each "
        "run).\n"
        "- change_brief: replaces your standing brief. Give `brief`, the WHOLE new brief.\n"
        "- change_schedule: moves one of your automations. Give `schedule`, and "
        "`automation` (its name) when you have more than one.\n"
        "- new_watch: wakes one of your automations between its scheduled runs, when a "
        "news feed carries a NEW item mentioning one of your words. Give `feed` (a feed's "
        "web address, or one of: Bloomberg Markets, Bloomberg Economics, Financial Times, "
        "BBC Business, MarketWatch, Investing.com Economy, Investing.com Forex), `words` "
        "(comma separated words or short phrases, matched whole, any capitals; choose "
        "ones that are rare enough to mean something, like 'intervention' or 'emergency "
        "meeting', not 'rates'), and `automation` when you have more than one.\n"
        "Do not ask again for something that is still waiting or was declined."
    ),
    {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "detail": {"type": "string"},
            "kind": {
                "type": "string",
                "enum": ["note", "new_automation", "change_brief", "change_schedule", "new_watch"],
            },
            "schedule": {"type": "string"},
            "task": {"type": "string"},
            "brief": {"type": "string"},
            "automation": {"type": "string"},
            "feed": {"type": "string"},
            "words": {"type": "string"},
        },
        "required": ["title"],
    },
)
async def ask_approval(args: dict[str, Any]) -> dict[str, Any]:
    from bran.teammates import TeammateError, action_summary, ask

    mate, run = _me()
    if mate is None:
        return _err("this run is not working as a teammate, so there is nobody's chat to ask in.")
    try:
        q = ask(
            mate.id, title=args.get("title") or "", detail=args.get("detail") or "",
            kind=args.get("kind") or "note", schedule=args.get("schedule") or "",
            task=args.get("task") or "", brief=args.get("brief") or "",
            automation=args.get("automation") or "", feed=args.get("feed") or "",
            words=args.get("words") or "", run_id=run.id if run else None,
        )
    except TeammateError as e:
        return _err(str(e))
    does = action_summary(q.action)
    return _ok(
        f"Asked (request_id={q.id}). It is waiting in your chat for the user's answer"
        + (f"; a yes: {does}" if does else ".")
        + " Nothing has changed yet. Do not act on it and do not ask again."
    )


@tool(
    "read_delivery",
    (
        "Read the whole of a report you delivered earlier, by its run_id (the ids of your "
        "recent deliveries are in your instructions). Use it before answering a question "
        "about a report: what you were shown of it may be cut short."
    ),
    {"run_id": str},
)
async def read_delivery(args: dict[str, Any]) -> dict[str, Any]:
    from bran.persistence import get_run
    from bran.teammates import owns_run

    mate, _ = _me()
    if mate is None:
        return _err("this run is not working as a teammate.")
    run = get_run((args.get("run_id") or "").strip())
    if run is None or not owns_run(mate, run):
        return _err("no report of yours has that run_id.")
    text = (run.result or "").strip()
    if not text:
        return _err(f"that run ended {run.status} without a report.")
    return _ok(f"[delivered {run.ended_at or run.started_at}]\n{text}")


@tool(
    "save_notes",
    (
        "Replace your notes with `notes` (markdown): the WHOLE text, not an addition. Your "
        "notes are the only thing you remember from one run or chat to the next, and you "
        "are shown them every time. Rewrite them when you learn something worth keeping: "
        "add it, correct what changed, drop what no longer matters. The user can read and "
        "edit them."
    ),
    {"notes": str},
)
async def save_notes(args: dict[str, Any]) -> dict[str, Any]:
    from bran.teammates import TeammateError, save_notes_fitting

    mate, _ = _me()
    if mate is None:
        return _err("this run is not working as a teammate, so it has no notes to keep.")
    try:
        rec, shortened = await save_notes_fitting(mate.id, args.get("notes") or "")
    except TeammateError as e:
        return _err(str(e))
    if shortened:
        return _ok(
            "Your notes were over the limit, so they were shortened before saving. This is "
            f"what was kept ({len(rec.notes)} characters); if something that matters is "
            f"missing, save them again with it put back.\n\n{rec.notes}"
        )
    return _ok(f"Notes saved ({len(rec.notes)} characters). You will be shown them next time.")


@tool(
    "hand_off",
    (
        "Hand a piece of work to another of the user's teammates (your colleagues are "
        "listed in your instructions). `to` is their name; `request` is everything they "
        "need: what you found, with its source, and what you want back. They do it as "
        "themselves and deliver the result in their own chat for the user; you do not "
        "wait for it, and you are shown how it went the next time you run. Use it when "
        "something belongs to a colleague's job, not to pass on your own."
    ),
    {"to": str, "request": str},
)
async def hand_off(args: dict[str, Any]) -> dict[str, Any]:
    from bran.teammates import TeammateError
    from bran.teammates import hand_off as give

    mate, run = _me()
    if mate is None:
        return _err("this run is not working as a teammate, so it has no colleagues.")
    try:
        rec = give(mate.id, args.get("to") or "", args.get("request") or "", run.id if run else None)
    except TeammateError as e:
        return _err(str(e))
    name = (rec.metadata.get("handoff") or {}).get("to_name")
    return _ok(
        f"Handed to {name} (run_id={rec.id}). They are working on it and will deliver it in "
        "their own chat. Do not wait for it or do it yourself; say in your reply that you "
        f"handed it to {name}."
    )


team_server = create_sdk_mcp_server(
    name="bran_team", version="0.1.0", tools=[ask_approval, read_delivery, save_notes, hand_off],
)
