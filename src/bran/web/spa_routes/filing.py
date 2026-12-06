"""Saving reports to the user's OneDrive (bran.filing)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, status

router = APIRouter()


def _state() -> dict[str, Any]:
    from bran import filing

    return {"enabled": filing.enabled(), "auto": filing.auto(), "root": filing.root()}


@router.get("/filing")
def filing_state() -> dict[str, Any]:
    return _state()


@router.post("/filing")
def set_filing(
    auto: Annotated[str | None, Form()] = None,
    root: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    """Change how reports are saved to OneDrive: `auto` switches saving every
    delivered report on or off; `root` is the folder they go in. Either may
    be sent alone."""
    from bran import filing

    if root is not None:
        try:
            filing.set_root(root)
        except filing.FilingError as e:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))
    if auto is not None:
        filing.set_auto(auto.lower() in ("true", "1", "yes", "on"))
    return _state()


@router.post("/runs/{run_id}/file")
async def file_report(run_id: str) -> dict[str, Any]:
    """Start saving a report and answer at once: the page reads the run again
    to see `metadata.filed` change from saving to saved (or failed)."""
    from bran.background import spawn_background
    from bran.filing import enabled, file_run
    from bran.persistence import get_run

    run = get_run(run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such report.")
    if not enabled():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Saving to OneDrive is not set up.")
    if run.status != "completed" or not (run.result or "").strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This run has no report to save.")
    spawn_background(file_run(run_id), name=f"filing:{run_id}")
    return {"status": "saving"}
