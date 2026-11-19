"""FoodChainPipeline: the price refresh as an AWS Step Functions workflow that only publishes validated data.

    Ingest (to staging/) → Validate → valid? ─ yes → Publish (clean/ + tables/) → done
                                            └ no  → SNS alert → failed (the live data is unchanged)
    any step errors (after 2 retries) → SNS alert → failed

The three steps are one Lambda (data/pipeline_lambda.py) from the same image as the monthly ingestion
(`foodchain-ingest`, data/Dockerfile) with another CMD, so infra/push_images.sh needs no change.

Learner Lab rules (docs/PLAN.md → "Learner Lab constraints"):
- The state machine, the Lambda and the (optional) schedule run as the pre-created `LabRole`: no IAM is created.
- Steps run one after another: one Lambda execution at a time (account limit: 10 concurrent).
- E-mail alerts need someone to confirm the subscription: pass `-c alert_email=you@example.com` at synth.
- The monthly schedule is created **disabled**: FoodChainApp's `MonthlyIngest` rule stays the live one until
  this workflow has been tested on AWS. Then enable it with `-c pipeline_schedule=on` (and remove MonthlyIngest).
"""

from aws_cdk import CfnOutput, Duration, Stack
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

INGEST_REPO = "foodchain-ingest"


class PipelineStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, bucket: s3.IBucket, image_tag: str,
                 alert_email: str | None = None, schedule_enabled: bool = False, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        lab_role = iam.Role.from_role_name(self, "LabRole", "LabRole", mutable=False)

        topic = sns.Topic(self, "Alerts", display_name="FoodChain AI alerts")
        if alert_email:
            topic.add_subscription(subscriptions.EmailSubscription(alert_email))

        steps = lambda_.DockerImageFunction(
            self, "PipelineSteps",
            code=lambda_.DockerImageCode.from_ecr(
                ecr.Repository.from_repository_name(self, "IngestRepo", INGEST_REPO),
                tag_or_digest=image_tag, cmd=["pipeline_lambda.handler"]),
            role=lab_role,
            architecture=lambda_.Architecture.X86_64,
            memory_size=1024,
            timeout=Duration.minutes(5),
            environment={"DATA_DIR": f"s3://{bucket.bucket_name}"},
            description=f"FoodChain AI price-refresh steps: ingest / validate / publish ({image_tag})",
        )

        run_id = sfn.JsonPath.string_at("$$.Execution.Name")

        def step(name: str) -> tasks.LambdaInvoke:
            task = tasks.LambdaInvoke(
                self, name.capitalize(), lambda_function=steps, payload_response_only=True,
                payload=sfn.TaskInput.from_object({"step": name, "run_id": run_id}),
                result_path=f"$.{name}")
            # Downloads from the World Bank / Eurostat sometimes time out: retry before giving up.
            task.add_retry(errors=["States.ALL"], max_attempts=2, interval=Duration.seconds(30), backoff_rate=2)
            return task

        ingest, validate, publish = step("ingest"), step("validate"), step("publish")

        def alert(name: str, text: str, detail: str) -> tasks.SnsPublish:
            return tasks.SnsPublish(
                self, name, topic=topic, subject="FoodChain AI: price refresh not published",
                message=sfn.TaskInput.from_text(sfn.JsonPath.format(
                    text + " Run {}: {}. The website keeps the last good data.",
                    run_id, sfn.JsonPath.json_to_string(sfn.JsonPath.object_at(detail)))),
                result_path=sfn.JsonPath.DISCARD)

        failed = sfn.Fail(self, "NotPublished", cause="Price refresh not published; see the SNS alert")
        error_alert = alert("AlertError", "A step failed.", "$.error").next(failed)
        for task in (ingest, validate, publish):
            task.add_catch(error_alert, result_path="$.error")

        definition = ingest.next(validate).next(
            sfn.Choice(self, "Valid?")
            .when(sfn.Condition.boolean_equals("$.validate.valid", True),
                  publish.next(sfn.Succeed(self, "Published")))
            .otherwise(alert("AlertInvalid", "New data failed validation.", "$.validate.problems").next(failed)))

        machine = sfn.StateMachine(
            self, "PriceRefresh", state_machine_name="foodchain-price-refresh",
            definition_body=sfn.DefinitionBody.from_chainable(definition),
            role=lab_role, timeout=Duration.minutes(30))

        events.Rule(
            self, "MonthlyRefresh", enabled=schedule_enabled,
            schedule=events.Schedule.cron(minute="0", hour="6", day="20"),
            targets=[targets.SfnStateMachine(machine, role=lab_role)],
            description="FoodChain AI: validated price refresh on the 20th of each month")

        # A failed run also shows up as an alarm (console + the same SNS topic).
        cloudwatch.Alarm(
            self, "RefreshFailed", metric=machine.metric_failed(period=Duration.hours(1), statistic="Sum"),
            threshold=1, evaluation_periods=1, treat_missing_data=cloudwatch.TreatMissingData.NOT_BREACHING,
            alarm_description="FoodChain AI price refresh failed (data not published)",
        ).add_alarm_action(cw_actions.SnsAction(topic))

        CfnOutput(self, "StateMachineArn", value=machine.state_machine_arn,
                  description="aws stepfunctions start-execution --state-machine-arn <this>")
        CfnOutput(self, "AlertTopicArn", value=topic.topic_arn)
