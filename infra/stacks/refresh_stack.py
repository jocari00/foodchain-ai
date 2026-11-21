"""FoodChainRefresh: the weekly Open Food Facts product refresh as an ECS Fargate task.

    EventBridge (weekly) → Fargate task (data/off.Dockerfile, image `foodchain-off`)
        off_spain.py → ingredients.py → exposure.py, with DATA_DIR=s3://<bucket>

Why Fargate and not Lambda: DuckDB scans the 7.9 GB Open Food Facts Parquet on Hugging Face (only the Spain
rows and the needed columns), which takes longer than Lambda's 15-minute limit. A Fargate task is pay-per-use:
it only costs while it runs (2 vCPU / 8 GB ≈ $0.10 per hour).

Learner Lab rules (docs/PLAN.md → "Learner Lab constraints"):
- Task role, execution role and the schedule all use the pre-created `LabRole`: no IAM is created.
- Own small VPC with public subnets only and **no NAT gateway** (a NAT costs money every hour). The task gets
  a public IP to reach Hugging Face and S3. No `Vpc.from_lookup`, so `cdk synth` needs no credentials.
- The weekly schedule is created **disabled** until the task has run once by hand (see the `RunTaskCommand`
  output). Then enable it with `-c off_schedule=on`.
"""

from aws_cdk import CfnOutput, RemovalPolicy, Stack, Token
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr as ecr
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from constructs import Construct

from stacks.app_stack import LLM_SECRET_NAME

OFF_REPO = "foodchain-off"


class RefreshStack(Stack):
    @property
    def availability_zones(self) -> list[str]:
        """Two named AZs instead of a lookup. With lab credentials the account is known, and CDK would then
        look the AZs up at synth time (through a bootstrap role we don't have); without that lookup the
        template gets placeholder "dummy1a" subnets that fail to deploy."""
        region = "us-east-1" if Token.is_unresolved(self.region) else self.region
        return [f"{region}a", f"{region}b"]

    def __init__(self, scope: Construct, construct_id: str, *, bucket: s3.IBucket, image_tag: str,
                 schedule_enabled: bool = False, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        lab_role = iam.Role.from_role_name(self, "LabRole", "LabRole", mutable=False)

        # Public subnets only, no NAT gateway: the task reaches the internet through its own public IP.
        vpc = ec2.Vpc(
            self, "Vpc", max_azs=2, nat_gateways=0,
            subnet_configuration=[ec2.SubnetConfiguration(name="public", subnet_type=ec2.SubnetType.PUBLIC)],
        )
        # Outbound only (downloads from Hugging Face, writes to S3); nothing can connect in.
        security_group = ec2.SecurityGroup(self, "TaskSecurityGroup", vpc=vpc, allow_all_outbound=True,
                                           description="FoodChain AI OFF refresh task: outbound only")
        cluster = ecs.Cluster(self, "Cluster", vpc=vpc, cluster_name="foodchain")

        log_group = logs.LogGroup(self, "Logs", log_group_name="/foodchain/off-refresh",
                                  retention=logs.RetentionDays.ONE_WEEK, removal_policy=RemovalPolicy.DESTROY)

        task = ecs.FargateTaskDefinition(
            self, "OffRefreshTask", family="foodchain-off-refresh",
            cpu=2048, memory_limit_mib=8192,  # start here; check the peak memory in CloudWatch after a run
            ephemeral_storage_gib=30,  # the 7.9 GB dump is downloaded to disk first (#107), plus DuckDB temp files
            task_role=lab_role, execution_role=lab_role,
        )
        task.add_container(
            "off",
            image=ecs.ContainerImage.from_ecr_repository(
                ecr.Repository.from_repository_name(self, "OffRepo", OFF_REPO), tag=image_tag),
            # The Hugging Face token (HF 429s anonymous AWS reads, #88) is read at run time from this secret;
            # only the secret's NAME is in the task definition, never the token.
            environment={"DATA_DIR": f"s3://{bucket.bucket_name}", "LLM_SECRET_NAME": LLM_SECRET_NAME},
            logging=ecs.LogDrivers.aws_logs(stream_prefix="off", log_group=log_group),
        )

        public_subnets = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC)
        events.Rule(
            self, "WeeklyRefresh", enabled=schedule_enabled,
            schedule=events.Schedule.cron(minute="0", hour="4", week_day="MON"),
            targets=[targets.EcsTask(
                cluster=cluster, task_definition=task, role=lab_role,
                subnet_selection=public_subnets, assign_public_ip=True, security_groups=[security_group],
                platform_version=ecs.FargatePlatformVersion.LATEST,
            )],
            description="FoodChain AI: weekly Open Food Facts refresh (Fargate task), Mondays 04:00 UTC",
        )

        subnet = vpc.public_subnets[0].subnet_id
        CfnOutput(self, "RunTaskCommand", description="Run the refresh once by hand (lab credentials)", value=(
            f"aws ecs run-task --cluster {cluster.cluster_name} --launch-type FARGATE"
            f" --task-definition {task.task_definition_arn} --network-configuration"
            f" 'awsvpcConfiguration={{subnets=[{subnet}],securityGroups=[{security_group.security_group_id}],"
            f"assignPublicIp=ENABLED}}'"))
        CfnOutput(self, "LogGroupName", value=log_group.log_group_name)
