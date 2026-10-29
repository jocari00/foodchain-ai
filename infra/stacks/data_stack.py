"""FoodChainData: the S3 data lake.

Bucket layout (same as ./data locally, so DATA_DIR=s3://<bucket> just works):
    raw/       downloaded dumps (Open Food Facts); reproducible, expires after 90 days
    clean/     cleaned Parquet tables (off_spain, ingredients, hicp, commodity_prices, ...)
    features/  model inputs and scores
    models/    trained model files (SageMaker training jobs write here)
    tables/    one folder per table for Athena (Glue Data Catalog database `foodchain`, crawler `foodchain-tables`)
    athena-results/  Athena query results (workgroup `foodchain`)

AWS Academy Learner Lab rules this stack follows (see docs/PLAN.md → "Learner Lab constraints"):
- No IAM roles or policies are created: every service uses the pre-created `LabRole`.
- No custom resources (they need their own role), so the bucket is emptied by infra/teardown.sh.
- No AWS Budgets (not available): watch the lab budget panel instead.
"""

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_athena as athena
from aws_cdk import aws_glue as glue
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

        # Athena over the data lake: a Glue database, a crawler (run on demand, ~$0.07 a run) that creates one table
        # per folder under tables/, and a workgroup that keeps query results in the bucket.
        database = glue.CfnDatabase(self, "Catalog", catalog_id=self.account,
                                    database_input=glue.CfnDatabase.DatabaseInputProperty(name="foodchain"))
        crawler = glue.CfnCrawler(
            self, "TablesCrawler", name="foodchain-tables", role=self.lab_role.role_arn,
            database_name="foodchain",
            targets=glue.CfnCrawler.TargetsProperty(
                s3_targets=[glue.CfnCrawler.S3TargetProperty(path=f"s3://{self.bucket.bucket_name}/tables/")]),
        )
        crawler.add_dependency(database)
        athena.CfnWorkGroup(
            self, "Athena", name="foodchain", recursive_delete_option=True,
            work_group_configuration=athena.CfnWorkGroup.WorkGroupConfigurationProperty(
                enforce_work_group_configuration=True,
                bytes_scanned_cutoff_per_query=1_000_000_000,  # 1 GB cap per query ($0.005)
                result_configuration=athena.CfnWorkGroup.ResultConfigurationProperty(
                    output_location=f"s3://{self.bucket.bucket_name}/athena-results/")),
        )

        CfnOutput(self, "BucketName", value=self.bucket.bucket_name, description="Use as DATA_DIR=s3://<this>")
        CfnOutput(self, "LabRoleArn", value=self.lab_role.role_arn, description="Role for Lambda, Fargate, SageMaker, ...")
