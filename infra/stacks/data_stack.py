"""FoodChainData: the S3 data lake, cost alerts and the IAM roles that use them.

Bucket layout (same as ./data locally, so DATA_DIR=s3://<bucket> just works):
    raw/       downloaded dumps (Open Food Facts); reproducible, expires after 90 days
    clean/     cleaned Parquet tables (off_spain, ingredients, hicp, commodity_prices, ...)
    features/  model inputs
    models/    trained model files (training happens outside AWS)

Everything here can be rebuilt from the scripts in data/, so teardown deletes the data too.
"""

from aws_cdk import Annotations, CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from constructs import Construct

BUDGET_ALERTS_USD = [10, 25, 40]
MONTHLY_BUDGET_USD = 40


class DataStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, budget_email: str | None = None, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        self.bucket = s3.Bucket(
            self,
            "DataLake",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            versioned=False,
            lifecycle_rules=[s3.LifecycleRule(prefix="raw/", expiration=Duration.days(90))],
            # Data is reproducible from data/*.py: `cdk destroy` removes bucket and contents.
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
        )

        # Who runs our code on AWS: Lambda functions and Fargate tasks.
        compute = iam.CompositePrincipal(
            iam.ServicePrincipal("lambda.amazonaws.com"),
            iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
        )
        logs = iam.ManagedPolicy.from_aws_managed_policy_name("service-role/AWSLambdaBasicExecutionRole")

        # Ingestion (price Lambdas, Open Food Facts Fargate task): writes raw/ and clean/.
        self.ingest_role = iam.Role(
            self, "IngestRole", assumed_by=compute, managed_policies=[logs],
            description="FoodChain ingestion: read/write raw/ and clean/",
        )
        for prefix in ["raw/*", "clean/*"]:
            self.bucket.grant_read_write(self.ingest_role, prefix)

        # API and scoring: read clean/, features/, models/; write features/ (scores).
        self.app_role = iam.Role(
            self, "AppRole", assumed_by=compute, managed_policies=[logs],
            description="FoodChain API and scoring: read clean/ features/ models/, write features/",
        )
        for prefix in ["clean/*", "features/*", "models/*"]:
            self.bucket.grant_read(self.app_role, prefix)
        self.bucket.grant_write(self.app_role, "features/*")

        # Cost alerts: email when actual or forecast spend crosses each threshold of a $40 monthly budget.
        if budget_email:
            budgets.CfnBudget(
                self,
                "MonthlyBudget",
                budget=budgets.CfnBudget.BudgetDataProperty(
                    budget_name="foodchain-monthly",
                    budget_type="COST",
                    time_unit="MONTHLY",
                    budget_limit=budgets.CfnBudget.SpendProperty(amount=MONTHLY_BUDGET_USD, unit="USD"),
                ),
                notifications_with_subscribers=[
                    budgets.CfnBudget.NotificationWithSubscribersProperty(
                        notification=budgets.CfnBudget.NotificationProperty(
                            notification_type=kind,
                            comparison_operator="GREATER_THAN",
                            threshold=usd,
                            threshold_type="ABSOLUTE_VALUE",
                        ),
                        subscribers=[budgets.CfnBudget.SubscriberProperty(subscription_type="EMAIL", address=budget_email)],
                    )
                    for usd in BUDGET_ALERTS_USD
                    for kind in ["ACTUAL", "FORECASTED"]
                ],
            )
        else:
            Annotations.of(self).add_warning(
                "No budget alerts: pass -c budget_email=you@example.com (or set BUDGET_EMAIL) when deploying."
            )

        CfnOutput(self, "BucketName", value=self.bucket.bucket_name, description="Use as DATA_DIR=s3://<this>")
        CfnOutput(self, "IngestRoleArn", value=self.ingest_role.role_arn)
        CfnOutput(self, "AppRoleArn", value=self.app_role.role_arn)
