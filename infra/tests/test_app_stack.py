"""Checks on the FoodChainApp template (no AWS account needed)."""

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from stacks.app_stack import AppStack
from stacks.data_stack import DataStack


def template() -> Template:
    app = cdk.App()
    data = DataStack(app, "Data", synthesizer=cdk.BootstraplessSynthesizer())
    stack = AppStack(app, "App", bucket=data.bucket, image_tag="abc123", synthesizer=cdk.BootstraplessSynthesizer())
    return Template.from_stack(stack)


def test_two_container_functions_with_public_urls():
    t = template()
    t.resource_count_is("AWS::Lambda::Function", 3)  # api, web, monthly ingestion (no URL)
    t.resource_count_is("AWS::Lambda::Url", 2)
    t.all_resources_properties("AWS::Lambda::Url", {"AuthType": "NONE"})
    t.all_resources_properties("AWS::Lambda::Function", {"PackageType": "Image", "Architectures": ["x86_64"]})


def test_functions_use_lab_role_and_pinned_image_tag():
    funcs = template().find_resources("AWS::Lambda::Function")
    for f in funcs.values():
        assert "LabRole" in str(f["Properties"]["Role"])
        assert "abc123" in str(f["Properties"]["Code"]["ImageUri"])


def test_api_reads_s3_and_web_points_to_api_url():
    t = template()
    t.has_resource_properties("AWS::Lambda::Function", {
        "MemorySize": 2048,
        "Environment": {"Variables": Match.object_like({"DATA_DIR": Match.any_value(), "MODELS_DIR": Match.any_value()})},
    })
    t.has_resource_properties("AWS::Lambda::Function", {
        "MemorySize": 1024,
        "Environment": {"Variables": {"API_URL": Match.any_value()}},
    })


def test_llm_keys_come_from_secrets_manager_not_the_template():
    t = template()
    t.has_resource_properties("AWS::Lambda::Function", {
        "Environment": {"Variables": Match.object_like({"LLM_SECRET_NAME": "foodchain/llm-api-keys"})},
    })
    text = str(t.to_json())
    assert "API_KEY" not in text


def test_learner_lab_no_iam_no_custom_resources():
    types = {r["Type"] for r in template().to_json()["Resources"].values()}
    forbidden = {t for t in types if t.startswith("AWS::IAM::") or t.startswith("Custom::")}
    assert forbidden == set(), forbidden
    assert "AWS::ECR::Repository" not in types  # repos are created by push_images.sh


def test_monthly_ingestion_schedule_without_iam():
    t = template()
    t.has_resource_properties("AWS::Events::Rule", {"ScheduleExpression": "cron(0 6 20 * ? *)"})
    # EventBridge → ingestion is allowed by a resource policy on the function, not an IAM role
    t.has_resource_properties("AWS::Lambda::Permission", {"Principal": "events.amazonaws.com"})
    t.has_resource_properties("AWS::Lambda::Function", {
        "Timeout": 300,
        "Environment": {"Variables": {"DATA_DIR": Match.any_value()}},
    })


def test_error_alarms_and_dashboard():
    t = template()
    t.resource_count_is("AWS::CloudWatch::Alarm", 3)
    t.resource_count_is("AWS::CloudWatch::Dashboard", 1)
