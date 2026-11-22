"""Keep-warm pings (#108) in FoodChainApp: off by default, two GET API destinations, LabRole, no IAM."""

import json

import aws_cdk as cdk
from aws_cdk.assertions import Template

from stacks.app_stack import AppStack
from stacks.data_stack import DataStack


def template(**kwargs) -> Template:
    app = cdk.App()
    data = DataStack(app, "Data", synthesizer=cdk.BootstraplessSynthesizer())
    stack = AppStack(app, "App", bucket=data.bucket, image_tag="abc123",
                     synthesizer=cdk.BootstraplessSynthesizer(), **kwargs)
    return Template.from_stack(stack)


def keep_warm_rule(t: Template) -> dict:
    rules = [r for r in t.find_resources("AWS::Events::Rule").values()
             if "keep the demo warm" in r["Properties"].get("Description", "")]
    assert len(rules) == 1
    return rules[0]["Properties"]


def test_off_by_default_and_on_with_the_flag():
    assert keep_warm_rule(template())["State"] == "DISABLED"
    rule = keep_warm_rule(template(keep_warm=True))
    assert rule["State"] == "ENABLED" and rule["ScheduleExpression"] == "rate(5 minutes)"


def test_pings_api_health_and_web_home_with_get():
    t = template()
    destinations = list(t.find_resources("AWS::Events::ApiDestination").values())
    assert len(destinations) == 2
    endpoints = json.dumps([d["Properties"]["InvocationEndpoint"] for d in destinations])
    assert "health" in endpoints and "en" in endpoints
    assert {d["Properties"]["HttpMethod"] for d in destinations} == {"GET"}
    rule = keep_warm_rule(t)
    assert len(rule["Targets"]) == 2
    for target in rule["Targets"]:
        assert "LabRole" in json.dumps(target["RoleArn"])


def test_no_iam_created():
    t = template(keep_warm=True)
    for kind in ("AWS::IAM::Role", "AWS::IAM::Policy", "AWS::IAM::ManagedPolicy"):
        t.resource_count_is(kind, 0)
