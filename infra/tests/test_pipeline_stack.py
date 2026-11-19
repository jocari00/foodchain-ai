"""Checks on the FoodChainPipeline template (no AWS account needed)."""

import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from stacks.data_stack import DataStack
from stacks.pipeline_stack import PipelineStack


def template(**kwargs) -> Template:
    app = cdk.App()
    data = DataStack(app, "Data", synthesizer=cdk.BootstraplessSynthesizer())
    stack = PipelineStack(app, "Pipeline", bucket=data.bucket, image_tag="abc123",
                          synthesizer=cdk.BootstraplessSynthesizer(), **kwargs)
    return Template.from_stack(stack)


def test_no_iam_created_everything_runs_as_lab_role():
    t = template()
    for kind in ("AWS::IAM::Role", "AWS::IAM::Policy", "AWS::IAM::ManagedPolicy"):
        t.resource_count_is(kind, 0)
    t.resource_count_is("Custom::AWS", 0)
    for kind in ("AWS::Lambda::Function", "AWS::StepFunctions::StateMachine"):
        for r in t.find_resources(kind).values():
            assert "LabRole" in json.dumps(r["Properties"]["RoleArn" if "StepFunctions" in kind else "Role"])


def test_steps_lambda_reuses_ingest_image_with_its_own_cmd():
    function = next(iter(template().find_resources("AWS::Lambda::Function").values()))["Properties"]
    assert function["PackageType"] == "Image"
    assert function["ImageConfig"] == {"Command": ["pipeline_lambda.handler"]}
    assert "/foodchain-ingest:abc123" in json.dumps(function["Code"]["ImageUri"])


def test_workflow_publishes_only_after_validation_and_alerts_otherwise():
    t = template()
    machine = next(iter(t.find_resources("AWS::StepFunctions::StateMachine").values()))
    definition = json.dumps(machine["Properties"]["DefinitionString"])
    for state in ("Ingest", "Validate", "Valid?", "Publish", "AlertInvalid", "AlertError", "NotPublished"):
        assert f'\\"{state}\\"' in definition
    assert "$.validate.valid" in definition
    assert "sns:publish" in definition


def test_schedule_disabled_by_default_and_no_email_without_context():
    t = template()
    t.has_resource_properties("AWS::Events::Rule", {"State": "DISABLED"})
    t.resource_count_is("AWS::SNS::Subscription", 0)
    t = template(alert_email="team@example.com", schedule_enabled=True)
    t.has_resource_properties("AWS::Events::Rule", {"State": "ENABLED"})
    t.has_resource_properties("AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "team@example.com"})


def test_failed_run_alarm_notifies_topic():
    t = template()
    t.has_resource_properties("AWS::CloudWatch::Alarm", {
        "MetricName": "ExecutionsFailed",
        "AlarmActions": Match.any_value(),
    })
