"""Checks on the synthesized CloudFormation template (no AWS account needed)."""

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from stacks.data_stack import DataStack


def template(budget_email=None) -> Template:
    app = cdk.App()
    return Template.from_stack(DataStack(app, "Test", budget_email=budget_email))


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
    t = template()
    t.has_resource("AWS::S3::Bucket", {"DeletionPolicy": "Delete", "UpdateReplacePolicy": "Delete"})


def test_bucket_requires_ssl():
    t = template()
    t.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {"PolicyDocument": {"Statement": Match.array_with([
            Match.object_like({"Effect": "Deny", "Condition": {"Bool": {"aws:SecureTransport": "false"}}})
        ])}},
    )


def test_roles_are_scoped_to_prefixes():
    t = template()
    t.resource_count_is("AWS::IAM::Role", 3)  # ingest, app, + CDK's auto-delete helper
    policies = t.find_resources("AWS::IAM::Policy")
    text = str(policies)
    for prefix in ["/raw/*", "/clean/*", "/features/*", "/models/*"]:
        assert prefix in text
    assert "s3:*" not in text  # no wildcard S3 permissions


@pytest.mark.parametrize("email, expected", [(None, 0), ("team@example.com", 1)])
def test_budget_only_with_email(email, expected):
    t = template(email)
    t.resource_count_is("AWS::Budgets::Budget", expected)
    if email:
        t.has_resource_properties(
            "AWS::Budgets::Budget",
            {"NotificationsWithSubscribers": Match.array_with([
                Match.object_like({"Notification": Match.object_like({"Threshold": 10, "NotificationType": "ACTUAL"})}),
                Match.object_like({"Notification": Match.object_like({"Threshold": 40, "NotificationType": "FORECASTED"})}),
            ])},
        )
