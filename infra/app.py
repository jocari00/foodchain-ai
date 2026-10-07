#!/usr/bin/env python3
"""FoodChain AI on AWS. Synth: `npx aws-cdk@2 synth` (no credentials needed). Deploy: see infra/README.md."""

import os

import aws_cdk as cdk

from stacks.data_stack import DataStack

app = cdk.App()

# Never hardcoded: from `-c budget_email=...` or the BUDGET_EMAIL env var.
budget_email = app.node.try_get_context("budget_email") or os.getenv("BUDGET_EMAIL")

DataStack(
    app,
    "FoodChainData",
    budget_email=budget_email,
    # Account/region come from the CLI profile at deploy time; synth works without them.
    env=cdk.Environment(account=os.getenv("CDK_DEFAULT_ACCOUNT"), region=os.getenv("CDK_DEFAULT_REGION")),
    description="FoodChain AI: S3 data lake, IAM roles, budget alerts",
)
cdk.Tags.of(app).add("project", "foodchain-ai")

app.synth()
