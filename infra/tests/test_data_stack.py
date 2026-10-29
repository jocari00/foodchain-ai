"""Checks on the synthesized CloudFormation template (no AWS account needed).

Besides the bucket settings, these guard the Learner Lab rules: no IAM roles or policies, no custom
resources (they need their own role), no bootstrap dependency, no AWS Budgets.
"""

import json

import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from stacks.data_stack import DataStack


def template() -> Template:
    app = cdk.App()
    return Template.from_stack(DataStack(app, "Test", synthesizer=cdk.BootstraplessSynthesizer()))


def test_bucket_is_private_encrypted_and_expires_raw():
    t = template()
    t.resource_count_is("AWS::S3::Bucket", 1)
    t.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True, "BlockPublicPolicy": True,
                "IgnorePublicAcls": True, "RestrictPublicBuckets": True,
            },
            "BucketEncryption": Match.object_like({}),
            "LifecycleConfiguration": {
                "Rules": [Match.object_like({"Prefix": "raw/", "ExpirationInDays": 90, "Status": "Enabled"})]
            },
        },
    )


def test_bucket_is_deleted_on_teardown():
    template().has_resource("AWS::S3::Bucket", {"DeletionPolicy": "Delete", "UpdateReplacePolicy": "Delete"})


def test_bucket_requires_ssl():
    template().has_resource_properties(
        "AWS::S3::BucketPolicy",
        {"PolicyDocument": {"Statement": Match.array_with([
            Match.object_like({"Effect": "Deny", "Condition": {"Bool": {"aws:SecureTransport": "false"}}})
        ])}},
    )


def test_learner_lab_no_iam_no_custom_resources_no_budgets():
    resources = template().to_json()["Resources"]
    types = {r["Type"] for r in resources.values()}
    forbidden = {t for t in types if t.startswith("AWS::IAM::") or t.startswith("Custom::")
                 or t in {"AWS::Lambda::Function", "AWS::Budgets::Budget", "AWS::CloudFormation::CustomResource"}}
    assert forbidden == set(), f"Learner Lab cannot create these: {forbidden}"


def test_no_bootstrap_dependency():
    t = template().to_json()
    assert "BootstrapVersion" not in t.get("Parameters", {})
    assert "CheckBootstrapVersion" not in t.get("Rules", {})


def test_outputs_lab_role_arn():
    outputs = template().to_json()["Outputs"]
    assert "LabRole" in json.dumps(outputs["LabRoleArn"])


def test_athena_catalog_uses_lab_role_and_caps_scans():
    t = template()
    t.has_resource_properties("AWS::Glue::Database", {"DatabaseInput": {"Name": "foodchain"}})
    crawler = next(iter(t.find_resources("AWS::Glue::Crawler").values()))["Properties"]
    assert "LabRole" in str(crawler["Role"])
    t.has_resource_properties("AWS::Athena::WorkGroup", {
        "WorkGroupConfiguration": Match.object_like({"BytesScannedCutoffPerQuery": 1_000_000_000}),
    })
