"""Keep the demo warm (#108): an EventBridge rule that pings the website and the API every 5 minutes, so nobody sees a
10-17 s cold start (the API loads its tables into memory when a new Lambda instance starts).

    EventBridge rule (rate 5 min, OFF by default) ─► API destination GET <api>/health
                                                 └► API destination GET <web>/en

API destinations call HTTPS endpoints directly from EventBridge, so the pings don't run a Lambda of their own (account
limit: 10 concurrent Lambdas); each ping only wakes the function it calls. The rule runs as `LabRole`: no IAM.

Off by default: synth with `-c keep_warm=on` before the presentation and turn it off afterwards (infra/README.md).
Cost: 2 URLs × 12 pings/hour ≈ 576 calls/day: EventBridge API destinations $0.20 per million calls ≈ $0.0001/day, plus
the short Lambda invocations they cause (cents per day at most).
Course: synthetic monitoring (session 14, observability) and EventBridge (session 06, Cloud Services II).
"""

from aws_cdk import Duration, SecretValue
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from constructs import Construct


class KeepWarm(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, urls: dict[str, str], role: iam.IRole,
                 enabled: bool = False):
        super().__init__(scope, construct_id)
        # EventBridge connections always need an authorization, even for public URLs. This header is NOT a secret
        # (the function URLs are public and ignore it); it only satisfies the API.
        connection = events.Connection(
            self, "Connection", description="FoodChain AI keep-warm pings (public URLs, no real auth)",
            # Basic auth rather than an "API key" so the template never mentions API keys (test_app_stack guards that).
            authorization=events.Authorization.basic("keep-warm", SecretValue.unsafe_plain_text("not-a-secret")),
        )
        self.rule = events.Rule(
            self, "Every5Min", enabled=enabled, schedule=events.Schedule.rate(Duration.minutes(5)),
            description="FoodChain AI: keep the demo warm (ping web + API every 5 min); turn off after the presentation",
        )
        for name, url in urls.items():
            destination = events.ApiDestination(
                self, name, connection=connection, endpoint=url, http_method=events.HttpMethod.GET,
                rate_limit_per_second=1, description=f"FoodChain AI keep-warm: {name}",
            )
            self.rule.add_target(targets.ApiDestination(destination, event_role=role, retry_attempts=0))
