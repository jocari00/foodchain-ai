#!/usr/bin/env python3
"""FoodChain AI on AWS (AWS Academy Learner Lab). Synth: `npx aws-cdk@2 synth` (no credentials needed).

Learner Lab forbids creating IAM roles, and `cdk bootstrap` creates several, so the stacks use the
BootstraplessSynthesizer: `cdk deploy` sends the template with your lab credentials directly.
Consequence: stacks cannot use CDK "assets" (local files/Docker builds); container images are pushed
to ECR by script and referenced by URI. Deploy steps: infra/README.md.
"""

import os

import aws_cdk as cdk

from stacks.alerts_stack import AlertsStack
from stacks.app_stack import AppStack
from stacks.data_stack import DataStack
from stacks.pipeline_stack import PipelineStack
from stacks.refresh_stack import RefreshStack

app = cdk.App()

# Learner Lab allows us-east-1 / us-west-2 only; we use us-east-1.
env = cdk.Environment(account=os.getenv("CDK_DEFAULT_ACCOUNT"), region=os.getenv("CDK_DEFAULT_REGION", "us-east-1"))

data = DataStack(
    app,
    "FoodChainData",
    synthesizer=cdk.BootstraplessSynthesizer(),
    env=env,
    description="FoodChain AI: S3 data lake (Learner Lab: LabRole, no custom IAM)",
)

# Images are pushed by infra/push_images.sh, which prints the tag to deploy (the git commit).
AppStack(
    app,
    "FoodChainApp",
    bucket=data.bucket,
    image_tag=app.node.try_get_context("image_tag") or "latest",
    keep_warm=app.node.try_get_context("keep_warm") == "on",  # demo day: -c keep_warm=on (#108)
    synthesizer=cdk.BootstraplessSynthesizer(),
    env=env,
    description="FoodChain AI: API + web front end on Lambda (container images, function URLs)",
)
# Validated price refresh (Step Functions). Optional: -c alert_email=... -c pipeline_schedule=on
PipelineStack(
    app,
    "FoodChainPipeline",
    bucket=data.bucket,
    image_tag=app.node.try_get_context("image_tag") or "latest",
    alert_email=app.node.try_get_context("alert_email"),
    schedule_enabled=app.node.try_get_context("pipeline_schedule") == "on",
    synthesizer=cdk.BootstraplessSynthesizer(),
    env=env,
    description="FoodChain AI: validated price refresh (Step Functions, SNS alerts)",
)
# Weekly Open Food Facts refresh (Fargate task). Optional: -c off_schedule=on (after one run by hand).
RefreshStack(
    app,
    "FoodChainRefresh",
    bucket=data.bucket,
    image_tag=app.node.try_get_context("image_tag") or "latest",
    schedule_enabled=app.node.try_get_context("off_schedule") == "on",
    synthesizer=cdk.BootstraplessSynthesizer(),
    env=env,
    description="FoodChain AI: weekly Open Food Facts refresh (ECS Fargate task)",
)
# Watchlist alerts (DynamoDB + SQS with DLQ), run after each published price refresh. Optional: -c alerts_email=...
AlertsStack(
    app,
    "FoodChainAlerts",
    bucket=data.bucket,
    image_tag=app.node.try_get_context("image_tag") or "latest",
    alerts_email=app.node.try_get_context("alerts_email"),
    synthesizer=cdk.BootstraplessSynthesizer(),
    env=env,
    description="FoodChain AI: watchlist alerts (DynamoDB, SQS + dead-letter queue, SNS)",
)
cdk.Tags.of(app).add("project", "foodchain-ai")

app.synth()
