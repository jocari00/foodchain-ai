"""Watchlist alert Lambdas (data/alerts_lambda.py) with fake DynamoDB / SQS / SNS: no AWS needed."""

import json

import pandas as pd
import pytest

import alerts_lambda
import storage


class FakeTable:
    def __init__(self, items):
        self.items = {(i["commodity"], i["subscriber"]): dict(i) for i in items}

    def query(self, KeyConditionExpression, ExpressionAttributeValues):
        c = ExpressionAttributeValues[":c"]
        return {"Items": [dict(i) for (cc, _), i in self.items.items() if cc == c]}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues):
        self.items[(Key["commodity"], Key["subscriber"])]["last_alerted_month"] = ExpressionAttributeValues[":m"]


class FakeSQS:
    def __init__(self):
        self.sent = []

    def send_message(self, QueueUrl, MessageBody):
        self.sent.append(json.loads(MessageBody))


class FakeSNS:
    def __init__(self, fail_on=()):
        self.published, self.fail_on = [], fail_on

    def publish(self, TopicArn, Subject, Message):
        if any(word in Message for word in self.fail_on):
            raise RuntimeError("SNS throttled")
        self.published.append((Subject, Message))


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("ALERTS_QUEUE_URL", "https://sqs.example/foodchain-alerts")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:us-east-1:123:alerts")


def test_latest_changes_uses_main_series_last_two_months(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    df = pd.DataFrame({
        "date": pd.to_datetime(["2026-08-01", "2026-09-01", "2026-10-01", "2026-10-01", "2026-09-01", "2026-10-01"]),
        "commodity": ["cocoa", "cocoa", "cocoa", "cocoa", "sugar", "sugar"],
        "is_main": [True, True, True, False, True, True],
        "price": [8.0, 10.0, 11.0, 99.0, 0.40, 0.38],
        "unit": ["$/kg"] * 4 + ["$/kg"] * 2,
    })
    storage.write_parquet(df, storage.path("clean", "commodity_prices.parquet"))
    changes = alerts_lambda.latest_changes()
    assert changes["cocoa"]["month"] == "2026-10"
    assert changes["cocoa"]["change_pct"] == 10.0  # 10 → 11; the non-main 99.0 is ignored
    assert changes["sugar"]["change_pct"] == -5.0


@pytest.mark.parametrize("threshold, change, expected", [
    (10, 12.0, True), (10, 9.9, False), (10, -15.0, False),   # positive threshold: rises only
    (-5, -6.0, True), (-5, -4.0, False), (-5, 20.0, False),   # negative threshold: falls only
])
def test_crossed(threshold, change, expected):
    assert alerts_lambda.crossed(threshold, change) is expected


CHANGES = {"cocoa": {"month": "2026-10", "price": 11.0, "unit": "$/kg", "change_pct": 12.0},
           "sugar": {"month": "2026-10", "price": 0.38, "unit": "$/kg", "change_pct": -5.0}}


def test_check_queues_only_crossed_thresholds_once_per_month():
    table = FakeTable([
        {"commodity": "cocoa", "subscriber": "ana@example.com", "threshold_pct": 10},   # crossed
        {"commodity": "cocoa", "subscriber": "ben@example.com", "threshold_pct": 20},   # not crossed
        {"commodity": "sugar", "subscriber": "ana@example.com", "threshold_pct": -3},   # crossed (fall)
        {"commodity": "cocoa", "subscriber": "cai@example.com", "threshold_pct": 5,
         "last_alerted_month": "2026-10"},                                              # already alerted
    ])
    sqs = FakeSQS()
    result = alerts_lambda.check_watchlists({}, None, table=table, sqs=sqs, changes=CHANGES)
    assert result["queued"] == 2
    assert sorted((m["commodity"], m["subscriber"]) for m in sqs.sent) == [
        ("cocoa", "ana@example.com"), ("sugar", "ana@example.com")]
    assert table.items[("cocoa", "ana@example.com")]["last_alerted_month"] == "2026-10"

    # Same data again (e.g. the refresh re-ran): nothing new is queued.
    again = alerts_lambda.check_watchlists({}, None, table=table, sqs=sqs, changes=CHANGES)
    assert again["queued"] == 0 and len(sqs.sent) == 2


def sqs_event(*messages):
    return {"Records": [{"messageId": f"m{i}", "body": json.dumps(m)} for i, m in enumerate(messages)]}


ALERT = {"subscriber": "ana@example.com", "commodity": "cocoa", "threshold_pct": 10.0, **CHANGES["cocoa"]}


def test_send_publishes_each_alert():
    sns = FakeSNS()
    assert alerts_lambda.send_alerts(sqs_event(ALERT), sns=sns) == {"batchItemFailures": []}
    subject, body = sns.published[0]
    assert subject == "FoodChain AI: cocoa up 12.0% in 2026-10"
    assert "ana@example.com" in body and "+12.0%" in body and "+10.0%" in body


def test_send_reports_only_failed_messages_for_retry():
    bad = {**ALERT, "subscriber": "zoe@example.com"}
    sns = FakeSNS(fail_on=("zoe@example.com",))
    result = alerts_lambda.send_alerts(sqs_event(ALERT, bad, {"broken": True}), sns=sns)
    assert result == {"batchItemFailures": [{"itemIdentifier": "m1"}, {"itemIdentifier": "m2"}]}
    assert len(sns.published) == 1  # the good one went out; SQS retries m1 and m2, then the DLQ
