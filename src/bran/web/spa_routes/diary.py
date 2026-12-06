"""The diary shown on Today: today's calendar and what is waiting in the mail."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter()


@router.get("/diary")
def diary() -> dict[str, Any]:
    from bran.diary import stored

    return stored()


@router.post("/diary/refresh")
async def refresh_diary() -> dict[str, Any]:
    """Start a refresh and answer at once: the page polls until `running`
    clears. (A refresh is an agent run and takes a minute or so.)"""
    from bran.background import spawn_background
    from bran.diary import enabled, refresh, stored

    state = stored()
    if enabled() and not state["running"]:
        spawn_background(refresh(), name="diary:refresh")
        state["running"] = True
    return state
