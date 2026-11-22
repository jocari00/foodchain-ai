"""FoodChainApp: the API and the web front end as Lambda container images with public function URLs, the monthly
price ingestion (Lambda on an EventBridge schedule), and CloudWatch alarms + a dashboard.

Learner Lab rules (docs/PLAN.md → "Learner Lab constraints"):
- Images are built and pushed to ECR by infra/push_images.sh (no CDK assets: the stacks are bootstrap-free).
- Both functions run as the pre-created `LabRole`; nothing here creates IAM roles or policies.
- Lambda is limited to 10 concurrent executions for the whole account: three functions, the ingestion runs once a month.
- EventBridge invokes the ingestion through a Lambda resource policy (AWS::Lambda::Permission), not an IAM role.
- No SNS e-mail alerts yet (a subscription needs someone to confirm it by e-mail): alarms show in the console.
"""

from aws_cdk import CfnOutput, Duration, RemovalPolicy, SecretValue, Stack
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from stacks.keep_warm import KeepWarm

API_REPO, WEB_REPO, INGEST_REPO = "foodchain-api", "foodchain-web", "foodchain-ingest"
AUTH_CONFIG_SECRET = "foodchain/auth-config"  # Cognito ids for the watchlist login, written below (#100)
LLM_SECRET_NAME = "foodchain/llm-api-keys"  # created once by hand (infra/README.md), never in code


class AppStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, bucket: s3.IBucket, image_tag: str,
                 keep_warm: bool = False, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        lab_role = iam.Role.from_role_name(self, "LabRole", "LabRole", mutable=False)

        def function(name: str, repo: str, memory_mb: int, environment: dict, timeout_s: int = 60,
                     log_group: logs.ILogGroup | None = None, tracing: bool = False) -> lambda_.DockerImageFunction:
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
                log_group=log_group,
                # X-Ray traces (course session 14): LabRole must allow xray:PutTraceSegments; nothing is granted here.
                tracing=lambda_.Tracing.ACTIVE if tracing else lambda_.Tracing.DISABLED,
            )

        # Our own log groups (1-week retention), so metric filters exist even before the first invocation.
        def log_group(name: str) -> logs.LogGroup:
            return logs.LogGroup(self, f"{name}Logs", log_group_name=f"/foodchain/{name.lower()}",
                                 retention=logs.RetentionDays.ONE_WEEK, removal_policy=RemovalPolicy.DESTROY)

        api_logs, web_logs = log_group("Api"), log_group("Web")

        api = function("Api", API_REPO, 2048, log_group=api_logs, tracing=True, timeout_s=120, environment={  # QA5-1: agent  # tables in memory
            "DATA_DIR": f"s3://{bucket.bucket_name}",
            "MODELS_DIR": f"s3://{bucket.bucket_name}/models",
            "CORS_ORIGINS": "*",                    # the web app calls the API server-side; no browser calls
            "LLM_PROVIDER": "groq",
            "LLM_FALLBACK_PROVIDER": "gemini",
            "LLM_SECRET_NAME": LLM_SECRET_NAME,     # LabRole reads it; the keys never appear in the template
            "LLM_CACHE_DIR": "/tmp/llm-cache",      # only /tmp is writable on Lambda
            "WATCHLIST_TABLE": "foodchain-watchlist",  # /watchlist (FoodChainAlerts); fixed name, no cross-stack ref
            "AUTH_CONFIG_SECRET": AUTH_CONFIG_SECRET,  # read at runtime: an env var would make a dependency cycle
        })
        api_url = api.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        web = function("Web", WEB_REPO, 1024, {"API_URL": api_url.url}, log_group=web_logs, timeout_s=120)  # proxies Ask
        web_url = web.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)

        # Watchlist login (course session 04: OAuth2 + JWT). Cognito user pool with e-mail sign-up, the hosted login
        # page, and a public app client using the authorization-code flow with PKCE (no client secret in the web).
        # No IAM: e-mails come from Cognito's default sender, and there's no SMS (an SMS role would need IAM).
        user_pool = cognito.UserPool(
            self, "Users", user_pool_name="foodchain-users",
            self_sign_up_enabled=True,
            sign_in_aliases=cognito.SignInAliases(email=True),
            auto_verify=cognito.AutoVerifiedAttrs(email=True),
            account_recovery=cognito.AccountRecovery.EMAIL_ONLY,
            password_policy=cognito.PasswordPolicy(min_length=10, require_symbols=False),
            removal_policy=RemovalPolicy.DESTROY,   # demo accounts only; teardown removes everything
        )
        domain = user_pool.add_domain("Login", cognito_domain=cognito.CognitoDomainOptions(
            domain_prefix=f"foodchain-{self.account}"))   # globally unique per region: the account id makes it so
        client = user_pool.add_client(
            "Web", user_pool_client_name="foodchain-web", generate_secret=False,
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
                callback_urls=[f"{web_url.url}auth/callback", "http://localhost:3000/auth/callback"],
                logout_urls=[web_url.url, "http://localhost:3000/"]),
            supported_identity_providers=[cognito.UserPoolClientIdentityProvider.COGNITO],
            prevent_user_existence_errors=True,
            id_token_validity=Duration.hours(1),
        )
        # Not secret, but the store LabRole is known to read; the API loads it in api/auth_config.py.
        secretsmanager.Secret(
            self, "AuthConfig", secret_name=AUTH_CONFIG_SECRET,
            description="FoodChain AI watchlist login: Cognito user pool, app client and hosted-login domain",
            secret_object_value={
                "userPoolId": SecretValue.unsafe_plain_text(user_pool.user_pool_id),
                "clientId": SecretValue.unsafe_plain_text(client.user_pool_client_id),
                "domain": SecretValue.unsafe_plain_text(domain.base_url()),
                "region": SecretValue.unsafe_plain_text(self.region),
            },
            removal_policy=RemovalPolicy.DESTROY,
        )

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
        # Logs → metrics (course session 14): the agent writes one JSON line per tool call / answer / LLM failure
        # (api/agent/agent.py `log_event`); these filters turn them into metrics in the FoodChainAI namespace.
        ns = "FoodChainAI"
        api_logs.add_metric_filter("AgentToolCalls", metric_namespace=ns, metric_name="AgentToolCalls", metric_value="1",
                                   filter_pattern=logs.FilterPattern.string_value("$.event", "=", "agent_tool"),
                                   dimensions={"Tool": "$.tool"})
        api_logs.add_metric_filter("AgentAnswers", metric_namespace=ns, metric_name="AgentAnswers", metric_value="1",
                                   filter_pattern=logs.FilterPattern.string_value("$.event", "=", "agent_answer"))
        api_logs.add_metric_filter("AgentAnswerTime", metric_namespace=ns, metric_name="AgentAnswerMs",
                                   metric_value="$.ms", unit=cloudwatch.Unit.MILLISECONDS,
                                   filter_pattern=logs.FilterPattern.string_value("$.event", "=", "agent_answer"))
        llm_errors = api_logs.add_metric_filter(
            "LlmErrors", metric_namespace=ns, metric_name="LlmErrors", metric_value="1",
            filter_pattern=logs.FilterPattern.string_value("$.event", "=", "llm_error"))
        cloudwatch.Alarm(self, "LlmUnavailable", metric=llm_errors.metric(period=five_min, statistic="Sum"),
                         threshold=3, evaluation_periods=1, treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
                         alarm_description="FoodChain AI: the external LLM failed 3+ times in 5 minutes (agent answers 502)")

        # Saved CloudWatch Logs Insights queries (Logs → Insights → Saved queries).
        queries = {
            "Slowest agent answers": "fields @timestamp, ms, steps, tools, stopped, model "
                                     "| filter event = 'agent_answer' | sort ms desc | limit 20",
            "Agent tool usage": "filter event = 'agent_tool' | stats count(*) as calls, sum(ok = 0) as failed by tool "
                                "| sort calls desc",
            "LLM errors": "fields @timestamp, error | filter event = 'llm_error' | sort @timestamp desc | limit 50",
            "Slowest API invocations": "filter @type = 'REPORT' | fields @timestamp, @duration, @initDuration "
                                       "| sort @duration desc | limit 20",
        }
        for i, (title, query) in enumerate(queries.items()):
            logs.CfnQueryDefinition(self, f"Query{i}", name=f"FoodChainAI/{title}", query_string=query,
                                    log_group_names=[api_logs.log_group_name])

        # Dashboard: RED for each user-facing function (Rate, Errors, Duration p95), account concurrency against the
        # Learner Lab limit (USE: saturation), and the agent's own signals.
        dashboard = cloudwatch.Dashboard(self, "Dashboard", dashboard_name="FoodChainAI")
        functions = (api, web, ingest)

        def error_rate(fn: lambda_.IFunction, label: str) -> cloudwatch.MathExpression:
            e, i = f"e{label.lower()}", f"i{label.lower()}"  # ids must be unique within one graph
            return cloudwatch.MathExpression(
                expression=f"IF({i} > 0, 100 * {e} / {i}, 0)", label=label, period=five_min,
                using_metrics={e: fn.metric_errors(period=five_min, statistic="Sum"),
                               i: fn.metric_invocations(period=five_min, statistic="Sum")})

        concurrency = cloudwatch.Metric(namespace="AWS/Lambda", metric_name="ConcurrentExecutions",
                                        statistic="Maximum", period=Duration.minutes(1), label="Account concurrency")
        dashboard.add_widgets(
            cloudwatch.TextWidget(markdown="## FoodChain AI: RED (rate, errors, duration) per function, saturation, agent",
                                  width=24, height=1),
        )
        dashboard.add_widgets(
            cloudwatch.GraphWidget(title="Rate: requests per 5 min", width=8,
                                   left=[f.metric_invocations(period=five_min) for f in functions]),
            cloudwatch.GraphWidget(title="Errors: % of requests", width=8,
                                   left=[error_rate(api, "API"), error_rate(web, "Web")]),
            cloudwatch.GraphWidget(title="Duration: p95 (ms)", width=8,
                                   left=[f.metric_duration(period=five_min, statistic="p95") for f in (api, web)]),
        )
        dashboard.add_widgets(
            cloudwatch.GraphWidget(title="Saturation: concurrent executions (lab limit 10)", width=8, left=[concurrency],
                                   left_annotations=[cloudwatch.HorizontalAnnotation(value=10, label="Learner Lab limit")]),
            cloudwatch.GraphWidget(title="Throttles", width=8,
                                   left=[f.metric_throttles(period=five_min) for f in (api, web)]),
            cloudwatch.GraphWidget(title="Agent: answers, tool calls, LLM errors", width=8, left=[
                cloudwatch.Metric(namespace=ns, metric_name="AgentAnswers", statistic="Sum", period=five_min),
                cloudwatch.Metric(namespace=ns, metric_name="LlmErrors", statistic="Sum", period=five_min),
            ], right=[cloudwatch.Metric(namespace=ns, metric_name="AgentAnswerMs", statistic="p95", period=five_min,
                                        label="Agent answer p95 (ms)")]),
        )

        # Optional (#108): ping the web and API every 5 min so the demo never shows a cold start. -c keep_warm=on
        KeepWarm(self, "KeepWarm", role=lab_role, enabled=keep_warm,
                 urls={"ApiHealth": f"{api_url.url}health", "WebHome": f"{web_url.url}en"})

        CfnOutput(self, "ApiUrl", value=api_url.url)
        CfnOutput(self, "WebUrl", value=web_url.url, description="Open this in a browser")
        CfnOutput(self, "LoginDomain", value=domain.base_url(), description="Cognito hosted login (watchlist)")
