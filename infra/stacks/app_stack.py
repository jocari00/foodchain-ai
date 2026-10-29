"""FoodChainApp: the API and the web front end as Lambda container images with public function URLs.

Learner Lab rules (docs/PLAN.md → "Learner Lab constraints"):
- Images are built and pushed to ECR by infra/push_images.sh (no CDK assets: the stacks are bootstrap-free).
- Both functions run as the pre-created `LabRole`; nothing here creates IAM roles or policies.
- Lambda is limited to 10 concurrent executions for the whole account: two functions is fine for a demo.
"""

from aws_cdk import CfnOutput, Duration, Stack
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from constructs import Construct

API_REPO, WEB_REPO = "foodchain-api", "foodchain-web"
LLM_SECRET_NAME = "foodchain/llm-api-keys"  # created once by hand (infra/README.md), never in code


class AppStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, bucket: s3.IBucket, image_tag: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        lab_role = iam.Role.from_role_name(self, "LabRole", "LabRole", mutable=False)

        def function(name: str, repo: str, memory_mb: int, environment: dict) -> lambda_.DockerImageFunction:
            return lambda_.DockerImageFunction(
                self,
                name,
                code=lambda_.DockerImageCode.from_ecr(
                    ecr.Repository.from_repository_name(self, f"{name}Repo", repo), tag_or_digest=image_tag
                ),
                role=lab_role,
                architecture=lambda_.Architecture.X86_64,
                memory_size=memory_mb,
                timeout=Duration.seconds(60),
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
        })
        api_url = api.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        web = function("Web", WEB_REPO, 1024, {"API_URL": api_url.url})
        web_url = web.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        CfnOutput(self, "ApiUrl", value=api_url.url)
        CfnOutput(self, "WebUrl", value=web_url.url, description="Open this in a browser")
