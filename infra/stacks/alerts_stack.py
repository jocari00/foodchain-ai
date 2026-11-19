"""FoodChainAlerts: watchlist alerts with DynamoDB and an SQS queue with a dead-letter queue.

    price refresh (FoodChainPipeline) SUCCEEDED ─► EventBridge rule ─► λ check-watchlists ─► SQS foodchain-alerts
                                                                         reads DynamoDB        │ 3 failed receives
                                                                         foodchain-watchlist   ▼
                                                                    λ send-alerts ◄─ batch   DLQ ─► alarm ─► SNS
                                                                         └─► SNS topic (e-mail)

Logic: data/alerts_lambda.py. Both Lambdas reuse the `foodchain-ingest` image (data/Dockerfile) with another CMD,
so infra/push_images.sh needs no change. Watchers are added through the API (api/watchlist.py, POST /watchlist).

Wiring: an EventBridge rule on the price-refresh state machine's SUCCEEDED event, so FoodChainPipeline's
definition is not touched. Step Functions sends these status-change events to the default bus on its own.

Learner Lab rules (docs/PLAN.md → "Learner Lab constraints"):
- Every Lambda and the rule run as the pre-created `LabRole`: no IAM is created (the Lambda permission for
  EventBridge and the SQS queue policy are resource policies, not IAM).
- Pay-per-use only: on-demand DynamoDB ($0 idle), SQS, Lambda. The SQS consumer runs at most 2 at a time
  (account limit: 10 concurrent Lambdas).
- E-mail alerts need someone to confirm the subscription: pass `-c alerts_email=you@example.com` at synth.
"""

from aws_cdk import ArnFormat, CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from constructs import Construct

INGEST_REPO = "foodchain-ingest"
PRICE_REFRESH_MACHINE = "foodchain-price-refresh"  # state_machine_name in pipeline_stack.py


class AlertsStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, bucket: s3.IBucket, image_tag: str,
                 alerts_email: str | None = None, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        lab_role = iam.Role.from_role_name(self, "LabRole", "LabRole", mutable=False)

        # Who watches what. On-demand billing: nothing to pay while idle. Items can expire via `expires_at`.
        self.table = dynamodb.Table(
            self, "Watchlist", table_name="foodchain-watchlist",
            partition_key=dynamodb.Attribute(name="commodity", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="subscriber", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expires_at",
            removal_policy=RemovalPolicy.DESTROY,  # demo data only; the watchlist is rebuilt from the API
        )

        # Alerts to send. A message that fails 3 times goes to the DLQ (kept 14 days to look at it).
        dlq = sqs.Queue(self, "AlertsDLQ", queue_name="foodchain-alerts-dlq", retention_period=Duration.days(14))
        queue = sqs.Queue(
            self, "Alerts", queue_name="foodchain-alerts",
            visibility_timeout=Duration.seconds(180),  # > 6 × the consumer's 30 s timeout (AWS guidance)
            dead_letter_queue=sqs.DeadLetterQueue(queue=dlq, max_receive_count=3),
        )

        topic = sns.Topic(self, "AlertTopic", display_name="FoodChain AI watchlist alerts")
        if alerts_email:
            topic.add_subscription(subscriptions.EmailSubscription(alerts_email))

        repo = ecr.Repository.from_repository_name(self, "IngestRepo", INGEST_REPO)

        def function(name: str, handler: str, timeout_s: int, env: dict) -> lambda_.DockerImageFunction:
            return lambda_.DockerImageFunction(
                self, name,
                code=lambda_.DockerImageCode.from_ecr(repo, tag_or_digest=image_tag, cmd=[f"alerts_lambda.{handler}"]),
                role=lab_role, architecture=lambda_.Architecture.X86_64, memory_size=512,
                timeout=Duration.seconds(timeout_s), environment=env,
                description=f"FoodChain AI watchlist alerts: {handler} ({image_tag})",
            )

        check = function("CheckWatchlists", "check_watchlists", 120, {
            "DATA_DIR": f"s3://{bucket.bucket_name}",
            "WATCHLIST_TABLE": self.table.table_name,
            "ALERTS_QUEUE_URL": queue.queue_url,
        })
        send = function("SendAlerts", "send_alerts", 30, {"ALERTS_TOPIC_ARN": topic.topic_arn})
        send.add_event_source(sources.SqsEventSource(
            queue, batch_size=10, max_concurrency=2, report_batch_item_failures=True))

        # Run the check every time the validated price refresh (FoodChainPipeline) publishes new data.
        # Matched by its fixed name, not by passing the construct across stacks: a cross-stack reference would
        # create a CloudFormation export that blocks updating or deleting FoodChainPipeline.
        machine_arn = self.format_arn(service="states", resource="stateMachine", resource_name=PRICE_REFRESH_MACHINE,
                                      arn_format=ArnFormat.COLON_RESOURCE_NAME)
        events.Rule(
            self, "AfterPriceRefresh",
            event_pattern=events.EventPattern(
                source=["aws.states"], detail_type=["Step Functions Execution Status Change"],
                detail={"status": ["SUCCEEDED"], "stateMachineArn": [machine_arn]}),
            targets=[targets.LambdaFunction(check)],
            description="FoodChain AI: check the watchlists after each published price refresh",
        )

        # A message in the DLQ means an alert could not be sent 3 times: tell the team.
        cloudwatch.Alarm(
            self, "AlertsStuck",
            metric=dlq.metric_approximate_number_of_messages_visible(period=Duration.minutes(5), statistic="Maximum"),
            threshold=1, evaluation_periods=1, treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
            alarm_description="FoodChain AI: watchlist alerts in the dead-letter queue (could not be sent)",
        ).add_alarm_action(cw_actions.SnsAction(topic))

        CfnOutput(self, "WatchlistTable", value=self.table.table_name,
                  description="Set WATCHLIST_TABLE to this on the API Lambda (POST /watchlist)")
        CfnOutput(self, "AlertsQueueUrl", value=queue.queue_url)
        CfnOutput(self, "AlertsDlqUrl", value=dlq.queue_url)
        CfnOutput(self, "AlertTopicArn", value=topic.topic_arn)
        CfnOutput(self, "CheckWatchlistsFunction", value=check.function_name,
                  description="aws lambda invoke --function-name <this> out.json  (run a check by hand)")
