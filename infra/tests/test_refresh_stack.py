"""Checks on the FoodChainRefresh template (no AWS account needed)."""

import json
from pathlib import Path

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from stacks.data_stack import DataStack
from stacks.refresh_stack import RefreshStack


def template(**kwargs) -> Template:
    app = cdk.App()
    data = DataStack(app, "Data", synthesizer=cdk.BootstraplessSynthesizer())
    stack = RefreshStack(app, "Refresh", bucket=data.bucket, image_tag="abc123",
                         synthesizer=cdk.BootstraplessSynthesizer(), **kwargs)
    return Template.from_stack(stack)


def test_no_iam_created_everything_runs_as_lab_role():
    t = template()
    for kind in ("AWS::IAM::Role", "AWS::IAM::Policy", "AWS::IAM::ManagedPolicy"):
        t.resource_count_is(kind, 0)
    assert not [r for r in t.to_json()["Resources"].values() if r["Type"].startswith("Custom::")]

    task = next(iter(t.find_resources("AWS::ECS::TaskDefinition").values()))["Properties"]
    assert "LabRole" in json.dumps(task["TaskRoleArn"])
    assert "LabRole" in json.dumps(task["ExecutionRoleArn"])
    rule = next(iter(t.find_resources("AWS::Events::Rule").values()))["Properties"]
    assert "LabRole" in json.dumps(rule["Targets"][0]["RoleArn"])


def test_no_nat_gateway_and_task_gets_a_public_ip():
    t = template()
    t.resource_count_is("AWS::EC2::NatGateway", 0)
    t.resource_count_is("AWS::EC2::EIP", 0)
    for subnet in t.find_resources("AWS::EC2::Subnet").values():
        assert subnet["Properties"]["MapPublicIpOnLaunch"] is True
    t.has_resource_properties("AWS::Events::Rule", {"Targets": [Match.object_like({
        "EcsParameters": Match.object_like({
            "LaunchType": "FARGATE",
            "NetworkConfiguration": {"AwsVpcConfiguration": Match.object_like({"AssignPublicIp": "ENABLED"})},
        }),
    })]})


def test_synth_with_a_real_account_needs_no_az_lookup():
    # With lab credentials the account is concrete; a VPC with max_azs would then need a context lookup.
    app = cdk.App()
    env = cdk.Environment(account="123456789012", region="us-east-1")
    data = DataStack(app, "Data", synthesizer=cdk.BootstraplessSynthesizer(), env=env)
    RefreshStack(app, "Refresh", bucket=data.bucket, image_tag="abc123",
                 synthesizer=cdk.BootstraplessSynthesizer(), env=env)
    assembly = app.synth()
    manifest = json.loads((Path(assembly.directory) / "manifest.json").read_text())
    assert not manifest.get("missing"), manifest.get("missing")
    resources = assembly.get_stack_by_name("Refresh").template["Resources"].values()
    azs = sorted(r["Properties"]["AvailabilityZone"] for r in resources if r["Type"] == "AWS::EC2::Subnet")
    assert azs == ["us-east-1a", "us-east-1b"]


def test_task_runs_the_off_image_on_s3_with_2_vcpu_8_gb():
    t = template()
    t.has_resource_properties("AWS::ECS::TaskDefinition", {
        "Cpu": "2048", "Memory": "8192", "RequiresCompatibilities": ["FARGATE"],
    })
    container = next(iter(t.find_resources("AWS::ECS::TaskDefinition").values()))["Properties"]["ContainerDefinitions"][0]
    assert "/foodchain-off:abc123" in json.dumps(container["Image"])
    env = {e["Name"]: e["Value"] for e in container["Environment"]}
    assert "s3://" in json.dumps(env["DATA_DIR"])
    assert container["LogConfiguration"]["LogDriver"] == "awslogs"


def test_logs_kept_one_week():
    template().has_resource_properties("AWS::Logs::LogGroup", {"RetentionInDays": 7})


def test_weekly_schedule_disabled_by_default():
    template().has_resource_properties("AWS::Events::Rule", {"State": "DISABLED"})
    template(schedule_enabled=True).has_resource_properties("AWS::Events::Rule", {
        "State": "ENABLED", "ScheduleExpression": "cron(0 4 ? * MON *)",
    })


def test_task_gets_the_secret_name_never_a_token():
    container = next(iter(template().find_resources("AWS::ECS::TaskDefinition").values()))["Properties"][
        "ContainerDefinitions"][0]
    env = {e["Name"]: e["Value"] for e in container["Environment"]}
    assert env["LLM_SECRET_NAME"] == "foodchain/llm-api-keys"
    assert "HF_TOKEN" not in env and "hf_" not in json.dumps(container)


def test_task_has_disk_for_the_downloaded_dump():
    template().has_resource_properties("AWS::ECS::TaskDefinition", {"EphemeralStorage": {"SizeInGiB": 30}})
