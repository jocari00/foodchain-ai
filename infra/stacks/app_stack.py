"""FoodChainApp: the API and the web front end as Lambda container images with public function URLs, the monthly
price ingestion (Lambda on an EventBridge schedule), and CloudWatch alarms + a dashboard.

Learner Lab rules (docs/PLAN.md → "Learner Lab constraints"):
- Images are built and pushed to ECR by infra/push_images.sh (no CDK assets: the stacks are bootstrap-free).
- Both functions run as the pre-created `LabRole`; nothing here creates IAM roles or policies.
- Lambda is limited to 10 concurrent executions for the whole account: three functions, the ingestion runs once a month.
- EventBridge invokes the ingestion through a Lambda resource policy (AWS::Lambda::Permission), not an IAM role.
- No SNS e-mail alerts yet (a subscription needs someone to confirm it by e-mail): alarms show in the console.
"""

from aws_cdk import CfnOutput, Duration, Stack
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from constructs import Construct

API_REPO, WEB_REPO, INGEST_REPO = "foodchain-api", "foodchain-web", "foodchain-ingest"
LLM_SECRET_NAME = "foodchain/llm-api-keys"  # created once by hand (infra/README.md), never in code


class AppStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, bucket: s3.IBucket, image_tag: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        lab_role = iam.Role.from_role_name(self, "LabRole", "LabRole", mutable=False)

        def function(name: str, repo: str, memory_mb: int, environment: dict,
                     timeout_s: int = 60) -> lambda_.DockerImageFunction:
            return lambda_.DockerImageFunction(
                self,
                name,
                code=lambda_.DockerImageCode.from_ecr(
                    ecr.Repository.from_repository_name(self, f"{name}Repo", repo), tag_or_digest=image_tag
                ),
                role=lab_role,
                architecture=lambda_.Architecture.X86_64,
                memory_size=memory_mb,
                timeout=Duration.seconds(timeout_s),
                environment=environment,
                description=f"FoodChain AI {name.lower()} ({image_tag})",
            )

        api = function("Api", API_REPO, 2048, {   # loads the products + exposure tables in memory
            "DATA_DIR": f"s3://{bucket.bucket_name}",
            "MODELS_DIR": f"s3://{bucket.bucket_name}/models",
            "CORS_ORIGINS": "*",                    # the web app calls the API server-side; no browser calls
            "LLM_PROVIDER": "groq",
            "LLM_FALLBACK_PROVIDER": "gemini",
            "LLM_SECRET_NAME": LLM_SECRET_NAME,     # LabRole reads it; the keys never appear in the template
            "LLM_CACHE_DIR": "/tmp/llm-cache",      # only /tmp is writable on Lambda
            "WATCHLIST_TABLE": "foodchain-watchlist",  # /watchlist (FoodChainAlerts); fixed name, no cross-stack ref
        })
        api_url = api.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        web = function("Web", WEB_REPO, 1024, {"API_URL": api_url.url})
        web_url = web.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        # Monthly prices: Eurostat publishes the HICP mid-month, the World Bank Pink Sheet early in the month.
        ingest = function("Ingest", INGEST_REPO, 1024, {"DATA_DIR": f"s3://{bucket.bucket_name}"}, timeout_s=300)
        events.Rule(self, "MonthlyIngest", schedule=events.Schedule.cron(minute="0", hour="6", day="20"),
                    targets=[targets.LambdaFunction(ingest, retry_attempts=1)],
                    description="FoodChain AI: refresh commodity prices and HICP on the 20th of each month")

        # Alarms (in the CloudWatch console) and one dashboard for the demo and the cloud report.
        five_min = Duration.minutes(5)
        for name, fn in (("Api", api), ("Web", web), ("Ingest", ingest)):
            cloudwatch.Alarm(self, f"{name}Errors", metric=fn.metric_errors(period=five_min, statistic="Sum"),
                             threshold=1, evaluation_periods=1,
                             treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
                             alarm_description=f"FoodChain AI {name.lower()} Lambda returned errors")
        dashboard = cloudwatch.Dashboard(self, "Dashboard", dashboard_name="FoodChainAI")
        functions = (api, web, ingest)
        dashboard.add_widgets(
            cloudwatch.GraphWidget(title="Invocations", left=[f.metric_invocations(period=five_min) for f in functions]),
            cloudwatch.GraphWidget(title="Errors", left=[f.metric_errors(period=five_min) for f in functions]),
            cloudwatch.GraphWidget(title="Duration (p90, ms)",
                                   left=[f.metric_duration(period=five_min, statistic="p90") for f in functions]),
        )

        CfnOutput(self, "ApiUrl", value=api_url.url)
        CfnOutput(self, "WebUrl", value=web_url.url, description="Open this in a browser")
