"""Watchlist endpoints: a signed-in user's price alerts (#67 FoodChain Radar early warning; login #100).

    POST   /watchlist               {"commodity": "cocoa", "threshold_pct": 10}
    GET    /watchlist               the caller's watches
    DELETE /watchlist/{commodity}   one of the caller's watches

Every call needs `Authorization: Bearer <Cognito ID token>` (api/auth.py). The subscriber is ALWAYS the token's
e-mail, never something the caller sends, so a user can only see and delete their own watches.

Stored in the DynamoDB table named by WATCHLIST_TABLE (stack FoodChainAlerts), keyed (commodity, subscriber = e-mail),
as data/alerts_lambda.py expects. After each published monthly price refresh that Lambda checks every watch and
queues the alerts. threshold_pct > 0 alerts on a rise of at least that % month on month, < 0 on a fall.
No login configured, or no WATCHLIST_TABLE (e.g. locally): 503. No or invalid token: 401.
"""

import os
import time
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from api import scenario
from api.auth import current_email

router = APIRouter(tags=["watchlist"])
EXPIRES_AFTER_DAYS = 365  # DynamoDB TTL removes a watch after a year


class Watch(BaseModel):
    commodity: str = Field(examples=["cocoa"])
    threshold_pct: float = Field(ge=-90, le=500, description="Rise (> 0) or fall (< 0) in % month on month")

    @field_validator("threshold_pct")
    @classmethod
    def not_zero(cls, v: float) -> float:
        if v == 0:
            raise ValueError("threshold_pct must be positive (rise) or negative (fall), not 0")
        return v


def table():
    """The DynamoDB table. Tests replace this function with a fake."""
    name = os.getenv("WATCHLIST_TABLE")
    if not name:
        raise HTTPException(status_code=503, detail="Watchlist not configured (WATCHLIST_TABLE is not set)")
    import boto3  # in the API image; only needed on AWS

    return boto3.resource("dynamodb").Table(name)


def as_json(item: dict) -> dict:
    return {k: float(v) if isinstance(v, Decimal) else v for k, v in item.items()}


@router.post("/watchlist", status_code=201)
def add_watch(watch: Watch, email: str = Depends(current_email)):
    if watch.commodity not in scenario.taxonomy():
        raise HTTPException(status_code=404, detail=f"Unknown commodity {watch.commodity!r}")
    item = {"commodity": watch.commodity, "subscriber": email,
            "threshold_pct": Decimal(str(watch.threshold_pct)),  # DynamoDB stores numbers as Decimal
            "expires_at": int(time.time()) + EXPIRES_AFTER_DAYS * 86400}
    table().put_item(Item=item)
    return as_json(item)


@router.get("/watchlist")
def list_watches(email: str = Depends(current_email)):
    t = table()
    items = []
    for commodity in scenario.taxonomy():  # one cheap key lookup per commodity (5), no table scan
        found = t.get_item(Key={"commodity": commodity, "subscriber": email}).get("Item")
        if found:
            items.append(as_json(found))
    return {"subscriber": email, "watches": items}


@router.delete("/watchlist/{commodity}", status_code=204)
def delete_watch(commodity: str, email: str = Depends(current_email)):
    table().delete_item(Key={"commodity": commodity, "subscriber": email})
