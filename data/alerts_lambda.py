"""Watchlist alerts (FoodChain Radar early warning): two Lambdas, infra/stacks/alerts_stack.py.

    price refresh (Step Functions, #62) SUCCEEDED ─► check_watchlists ─► SQS foodchain-alerts ─► send_alerts ─► SNS
                                                                        (DLQ after 3 failed receives)

check_watchlists  reads the latest month of clean/commodity_prices.parquet, computes each commodity's % change vs the
                  month before, finds the watchers in DynamoDB whose threshold is crossed, and queues one message each.
send_alerts       takes a batch of queued messages and publishes each one to the SNS topic. A message that fails is
                  reported back (partial batch failure), so SQS retries only that one; after 3 tries it goes to the DLQ.

Watchlist item (DynamoDB foodchain-watchlist): {commodity (pk), subscriber (sk), threshold_pct, last_alerted_month,
expires_at (TTL)}. threshold_pct > 0 alerts on a rise of at least that %, < 0 on a fall of at least that %.
Each subscriber gets at most one alert per commodity and month (last_alerted_month), so a re-run doesn't repeat it.

Same image as data/ingest_lambda.py (data/Dockerfile, which has boto3 and DuckDB), with CMD alerts_lambda.<handler>.
Env: DATA_DIR, WATCHLIST_TABLE, ALERTS_QUEUE_URL (check_watchlists), ALERTS_TOPIC_ARN (send_alerts).
"""

import json
import os

import storage

PRICES = "clean/commodity_prices.parquet"


def latest_changes(con=None) -> dict[str, dict]:
    """{commodity: {"month": "2026-10", "change_pct": 4.2, "price": ..., "unit": ...}} for the main series."""
    con = con or storage.connect()
    rows = con.sql(f"""
        WITH ranked AS (
            SELECT commodity, date, price, unit,
                   row_number() OVER (PARTITION BY commodity ORDER BY date DESC) AS rn
            FROM '{storage.path(PRICES)}'
            WHERE is_main AND price IS NOT NULL
        )
        SELECT cur.commodity, strftime(cur.date, '%Y-%m'), cur.price, cur.unit, prev.price
        FROM ranked cur JOIN ranked prev ON prev.commodity = cur.commodity AND prev.rn = 2
        WHERE cur.rn = 1
    """).fetchall()
    return {c: {"month": month, "price": price, "unit": unit, "change_pct": round(100 * (price / prev - 1), 2)}
            for c, month, price, unit, prev in rows if prev}


def crossed(threshold_pct: float, change_pct: float) -> bool:
    return change_pct >= threshold_pct if threshold_pct > 0 else change_pct <= threshold_pct


def check_watchlists(event=None, context=None, *, table=None, sqs=None, changes=None) -> dict:
    """Queue one alert per watcher whose threshold the latest monthly change crosses."""
    if table is None or sqs is None:
        import boto3  # on AWS only; tests pass fakes
        table = table or boto3.resource("dynamodb").Table(os.environ["WATCHLIST_TABLE"])
        sqs = sqs or boto3.client("sqs")
    changes = changes if changes is not None else latest_changes()
    queued = 0
    for commodity, change in changes.items():
        watchers = table.query(KeyConditionExpression="commodity = :c",
                               ExpressionAttributeValues={":c": commodity}).get("Items", [])
        for w in watchers:
            if w.get("last_alerted_month") == change["month"]:
                continue  # already alerted for this month
            if not crossed(float(w["threshold_pct"]), change["change_pct"]):
                continue
            message = {"subscriber": w["subscriber"], "commodity": commodity,
                       "threshold_pct": float(w["threshold_pct"]), **change}
            sqs.send_message(QueueUrl=os.environ["ALERTS_QUEUE_URL"], MessageBody=json.dumps(message))
            table.update_item(Key={"commodity": commodity, "subscriber": w["subscriber"]},
                              UpdateExpression="SET last_alerted_month = :m",
                              ExpressionAttributeValues={":m": change["month"]})
            queued += 1
    print(json.dumps({"changes": changes, "queued": queued}))
    return {"queued": queued, "months": {c: v["month"] for c, v in changes.items()}}


def alert_text(m: dict) -> tuple[str, str]:
    direction = "up" if m["change_pct"] >= 0 else "down"
    subject = f"FoodChain AI: {m['commodity']} {direction} {abs(m['change_pct']):.1f}% in {m['month']}"
    body = (f"Hello {m['subscriber']},\n\n{m['commodity']} moved {m['change_pct']:+.1f}% month on month in "
            f"{m['month']} (now {m['price']:,.2f} {m.get('unit') or ''}), crossing your threshold of "
            f"{m['threshold_pct']:+.1f}%.\nExposed products and the expected shelf-price impact are on the "
            f"FoodChain Radar.\n")
    return subject[:100], body  # SNS subjects are limited to 100 characters


def send_alerts(event, context=None, *, sns=None) -> dict:
    """SQS batch → one SNS message each. Failed messages are returned so SQS retries only those."""
    if sns is None:
        import boto3
        sns = boto3.client("sns")
    failures = []
    for record in event.get("Records", []):
        try:
            subject, body = alert_text(json.loads(record["body"]))
            sns.publish(TopicArn=os.environ["ALERTS_TOPIC_ARN"], Subject=subject, Message=body)
        except Exception as e:  # noqa: BLE001 - any failure → retry this message, then DLQ
            print(f"alert {record.get('messageId')} failed: {e!r}")
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


if __name__ == "__main__":  # locally: show this month's changes (no AWS calls)
    print(json.dumps(latest_changes(), indent=2))
