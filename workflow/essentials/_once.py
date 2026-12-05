""" Claims that only one run gets, even when runs happen at the same time.

An AYON event hash is unique: the first run that stores an event with a
hash gets the claim, the others are refused by the server.
"""
import datetime
import hashlib
from typing import Optional

import ayon_api
from ayon_api.exceptions import HTTPRequestError


CLAIM_TOPIC = "workflow.once"
PERIODS = ["ever", "day", "hour"]


def period_key(per: str, now: Optional[datetime.datetime] = None) -> str:
    """ The part of a claim that changes with the period.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    if per == "ever":
        return ""
    if per == "day":
        return now.strftime("%Y-%m-%d")
    if per == "hour":
        return now.strftime("%Y-%m-%dT%H")
    raise ValueError(f"per must be one of {', '.join(PERIODS)}.")


def claim(
    key: str,
    item_id: str,
    project_name: Optional[str] = None,
    per: str = "ever",
    description: str = "",
) -> Optional[str]:
    """ The id of the claim when this run is the first to claim the key for
    the item (in the period), None when another run has it.
    """
    text = "|".join([key, project_name or "", item_id, period_key(per)])
    digest = hashlib.sha256(text.encode()).hexdigest()
    try:
        response = ayon_api.dispatch_event(
            CLAIM_TOPIC,
            event_hash=f"{CLAIM_TOPIC}.{digest}",
            project_name=project_name,
            description=description or f"{key} for {item_id}",
            summary={"key": key, "itemId": item_id, "per": per},
        )
    except HTTPRequestError as error:
        if getattr(error.response, "status_code", None) == 409:
            return None
        raise
    status = getattr(response, "status_code", 200)
    if status == 409:
        return None
    if status >= 400:
        response.raise_for_status()
    data = getattr(response, "data", None) or {}
    return data.get("id") or digest


def release(claim_id: str):
    """ Give a claim back, for a run that failed after it.
    """
    try:
        ayon_api.delete(f"events/{claim_id}")
    except Exception:
        pass
