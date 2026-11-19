"""Watchlist endpoints: who wants an alert when a commodity price moves (#67, FoodChain Radar early warning).

    POST   /watchlist                         {"commodity": "cocoa", "subscriber": "ana@example.com", "threshold_pct": 10}
    GET    /watchlist?subscriber=ana@...      that subscriber's watches
    DELETE /watchlist/{commodity}/{subscriber}

Stored in the DynamoDB table named by WATCHLIST_TABLE (stack FoodChainAlerts). After each published monthly price
refresh, data/alerts_lambda.py checks every watch and queues the alerts. threshold_pct > 0 alerts on a rise of at
least that % month on month, < 0 on a fall. Without WATCHLIST_TABLE (e.g. locally) the endpoints answer 503.
"""

import os
import time
from decimal import Decimal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from api import scenario

router = APIRouter(tags=["watchlist"])
EXPIRES_AFTER_DAYS = 365  # DynamoDB TTL removes a watch after a year


class Watch(BaseModel):
    commodity: str = Field(examples=["cocoa"])
    subscriber: str = Field(min_length=3, max_length=254, examples=["ana@example.com"])
    threshold_pct: float = Field(ge=-90, le=500, description="Rise (> 0) or fall (< 0) in % month on month")

    @field_validator("threshold_pct")
    @classmethod
    def not_zero(cls, v: float) -> float:
        if v == 0:
            raise ValueError("threshold_pct must be positive (rise) or negative (fall), not 0")
        return v

    @field_validator("subscriber")
    @classmethod
    def looks_like_email(cls, v: str) -> str:
        if "@" not in v or v.startswith("@") or v.endswith("@"):
            raise ValueError("subscriber must be an e-mail address")
        return v.strip().lower()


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
def add_watch(watch: Watch):
    if watch.commodity not in scenario.taxonomy():
        raise HTTPException(status_code=404, detail=f"Unknown commodity {watch.commodity!r}")
    item = {"commodity": watch.commodity, "subscriber": watch.subscriber,
            "threshold_pct": Decimal(str(watch.threshold_pct)),  # DynamoDB stores numbers as Decimal
            "expires_at": int(time.time()) + EXPIRES_AFTER_DAYS * 86400}
    table().put_item(Item=item)
    return as_json(item)


@router.get("/watchlist")
def list_watches(subscriber: str):
    subscriber = subscriber.strip().lower()
    t = table()
    items = []
    for commodity in scenario.taxonomy():  # one cheap key lookup per commodity (5), no table scan
        found = t.get_item(Key={"commodity": commodity, "subscriber": subscriber}).get("Item")
        if found:
            items.append(as_json(found))
    return {"subscriber": subscriber, "watches": items}


@router.delete("/watchlist/{commodity}/{subscriber}", status_code=204)
def delete_watch(commodity: str, subscriber: str):
    table().delete_item(Key={"commodity": commodity, "subscriber": subscriber.strip().lower()})
