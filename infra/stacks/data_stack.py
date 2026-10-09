"""FoodChainData: the S3 data lake.

Bucket layout (same as ./data locally, so DATA_DIR=s3://<bucket> just works):
    raw/       downloaded dumps (Open Food Facts); reproducible, expires after 90 days
    clean/     cleaned Parquet tables (off_spain, ingredients, hicp, commodity_prices, ...)
    features/  model inputs and scores
    models/    trained model files (SageMaker training jobs write here)

AWS Academy Learner Lab rules this stack follows (see docs/PLAN.md → "Learner Lab constraints"):
- No IAM roles or policies are created: every service uses the pre-created `LabRole`.
- No custom resources (they need their own role), so the bucket is emptied by infra/teardown.sh.
- No AWS Budgets (not available): watch the lab budget panel instead.
"""

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from constructs import Construct

LAB_ROLE = "LabRole"


class DataStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        self.bucket = s3.Bucket(
            self,
            "DataLake",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,  # a bucket policy, not an IAM policy: allowed in Learner Lab
            versioned=False,
            lifecycle_rules=[s3.LifecycleRule(prefix="raw/", expiration=Duration.days(90))],
            # Data is reproducible from data/*.py. CloudFormation can only delete an empty bucket:
            # infra/teardown.sh empties it first.
            removal_policy=RemovalPolicy.DESTROY,
        )

        # Pre-created by Learner Lab. Referenced only (never modified: no grants, which would create IAM policies).
        self.lab_role = iam.Role.from_role_name(self, "LabRole", LAB_ROLE, mutable=False)

        CfnOutput(self, "BucketName", value=self.bucket.bucket_name, description="Use as DATA_DIR=s3://<this>")
        CfnOutput(self, "LabRoleArn", value=self.lab_role.role_arn, description="Role for Lambda, Fargate, SageMaker, ...")
