"""Checks on the FoodChainApp template (no AWS account needed)."""

import json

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
    t.resource_count_is("AWS::CloudWatch::Alarm", 4)  # 3 Lambda error alarms + the LLM-unavailable alarm
    t.resource_count_is("AWS::CloudWatch::Dashboard", 1)


def test_observability_per_course_session_14():
    """Own log groups with retention, log metric filters on the agent's JSON lines, saved Logs Insights queries, a RED
    dashboard (p95, error %, account concurrency vs the lab limit) and X-Ray on the API, all without IAM."""
    t = template()
    t.resource_count_is("AWS::Logs::LogGroup", 2)
    t.all_resources_properties("AWS::Logs::LogGroup", {"RetentionInDays": 7})
    filters = [r["Properties"] for r in t.find_resources("AWS::Logs::MetricFilter").values()]
    assert {f["MetricTransformations"][0]["MetricName"] for f in filters} == {
        "AgentToolCalls", "AgentAnswers", "AgentAnswerMs", "LlmErrors"}
    tool = next(f for f in filters if f["MetricTransformations"][0]["MetricName"] == "AgentToolCalls")
    assert tool["MetricTransformations"][0]["Dimensions"] == [{"Key": "Tool", "Value": "$.tool"}]
    t.resource_count_is("AWS::Logs::QueryDefinition", 4)
    t.has_resource_properties("AWS::Lambda::Function", {"TracingConfig": {"Mode": "Active"}})
    body = json.dumps(t.find_resources("AWS::CloudWatch::Dashboard"))
    for needle in ("p95", "ConcurrentExecutions", "Learner Lab limit", "100 * eapi / iapi"):
        assert needle in body, needle
    t.resource_count_is("AWS::IAM::Policy", 0)


def test_cognito_login_without_iam_or_cycles():
    """Watchlist login (#100): a user pool with e-mail sign-up, a hosted domain, a public PKCE client whose callback is
    the web function URL, and the ids in a secret the API reads at runtime (an env var would be a dependency cycle)."""
    t = template()
    t.has_resource_properties("AWS::Cognito::UserPool", {"UsernameAttributes": ["email"], "AutoVerifiedAttributes": ["email"]})
    t.resource_count_is("AWS::Cognito::UserPoolDomain", 1)
    client = next(iter(t.find_resources("AWS::Cognito::UserPoolClient").values()))["Properties"]
    assert client["GenerateSecret"] is False and client["AllowedOAuthFlows"] == ["code"]
    assert set(client["AllowedOAuthScopes"]) == {"openid", "email"}
    assert "auth/callback" in json.dumps(client["CallbackURLs"]) and "WebFunctionUrl" in json.dumps(client["CallbackURLs"])
    secret = next(iter(t.find_resources("AWS::SecretsManager::Secret").values()))["Properties"]
    assert secret["Name"] == "foodchain/auth-config"
    api = next(f for f in t.find_resources("AWS::Lambda::Function").values()
               if "AUTH_CONFIG_SECRET" in json.dumps(f["Properties"].get("Environment", {})))
    assert api["Properties"]["Environment"]["Variables"]["AUTH_CONFIG_SECRET"] == "foodchain/auth-config"
    t.resource_count_is("AWS::IAM::Role", 0)
    t.resource_count_is("AWS::IAM::Policy", 0)
