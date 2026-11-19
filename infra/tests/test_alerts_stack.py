"""Checks on the FoodChainAlerts template (no AWS account needed)."""

import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from stacks.alerts_stack import AlertsStack
from stacks.data_stack import DataStack


def template(**kwargs) -> Template:
    app = cdk.App()
    env = cdk.Environment(account="123456789012", region="us-east-1")
    data = DataStack(app, "Data", synthesizer=cdk.BootstraplessSynthesizer(), env=env)
    stack = AlertsStack(app, "Alerts", bucket=data.bucket, image_tag="abc123",
                        synthesizer=cdk.BootstraplessSynthesizer(), env=env, **kwargs)
    return Template.from_stack(stack)


def test_no_iam_created_everything_runs_as_lab_role():
    t = template()
    for kind in ("AWS::IAM::Role", "AWS::IAM::Policy", "AWS::IAM::ManagedPolicy"):
        t.resource_count_is(kind, 0)
    assert not [r for r in t.to_json()["Resources"].values() if r["Type"].startswith("Custom::")]
    functions = t.find_resources("AWS::Lambda::Function")
    assert len(functions) == 2
    for f in functions.values():
        assert "LabRole" in json.dumps(f["Properties"]["Role"])


def test_watchlist_table_is_on_demand_with_ttl():
    template().has_resource_properties("AWS::DynamoDB::Table", {
        "TableName": "foodchain-watchlist",
        "BillingMode": "PAY_PER_REQUEST",
        "KeySchema": [{"AttributeName": "commodity", "KeyType": "HASH"},
                      {"AttributeName": "subscriber", "KeyType": "RANGE"}],
        "TimeToLiveSpecification": {"AttributeName": "expires_at", "Enabled": True},
    })


def test_queue_sends_to_dlq_after_3_failures_and_dlq_keeps_14_days():
    t = template()
    t.has_resource_properties("AWS::SQS::Queue", {
        "QueueName": "foodchain-alerts",
        "RedrivePolicy": {"deadLetterTargetArn": Match.any_value(), "maxReceiveCount": 3},
    })
    t.has_resource_properties("AWS::SQS::Queue", {"QueueName": "foodchain-alerts-dlq",
                                                  "MessageRetentionPeriod": 14 * 24 * 3600})


def test_consumer_is_capped_and_reports_partial_batch_failures():
    template().has_resource_properties("AWS::Lambda::EventSourceMapping", {
        "BatchSize": 10,
        "ScalingConfig": {"MaximumConcurrency": 2},
        "FunctionResponseTypes": ["ReportBatchItemFailures"],
    })


def test_lambdas_reuse_ingest_image_with_their_own_cmd():
    functions = template().find_resources("AWS::Lambda::Function").values()
    commands = sorted(f["Properties"]["ImageConfig"]["Command"][0] for f in functions)
    assert commands == ["alerts_lambda.check_watchlists", "alerts_lambda.send_alerts"]
    for f in functions:
        assert "/foodchain-ingest:abc123" in json.dumps(f["Properties"]["Code"]["ImageUri"])


def test_check_runs_after_successful_price_refresh_by_name():
    rule = next(iter(template().find_resources("AWS::Events::Rule").values()))["Properties"]
    pattern = rule["EventPattern"]
    assert pattern["source"] == ["aws.states"]
    assert pattern["detail-type"] == ["Step Functions Execution Status Change"]
    assert pattern["detail"]["status"] == ["SUCCEEDED"]
    assert "stateMachine:foodchain-price-refresh" in json.dumps(pattern["detail"]["stateMachineArn"])
    assert "Fn::ImportValue" not in json.dumps(rule)  # no cross-stack export on FoodChainPipeline


def test_dlq_alarm_and_optional_email():
    t = template()
    t.has_resource_properties("AWS::CloudWatch::Alarm", {
        "MetricName": "ApproximateNumberOfMessagesVisible", "AlarmActions": Match.any_value()})
    t.resource_count_is("AWS::SNS::Subscription", 0)
    template(alerts_email="team@example.com").has_resource_properties(
        "AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "team@example.com"})
