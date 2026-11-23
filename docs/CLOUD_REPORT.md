# FoodChain AI on AWS: Cloud Solutions report

Final version for the 24 Nov 2026 presentation. Architecture diagrams and the list of resources per stack are in
[`ARCHITECTURE.md`](ARCHITECTURE.md). How each course session is covered is in
[`CLOUD_COURSE_MAPPING.md`](CLOUD_COURSE_MAPPING.md). Model results are in [`RESULTS.md`](RESULTS.md).

## Summary

- **Live:** https://snysfaipidvnoph7m642gdbdsu0gaegi.lambda-url.us-east-1.on.aws/ (`/en`, `/es`), in Jordi's Learner Lab, `us-east-1`.
- **Reproducible:** the same repo deployed **all five stacks into a second account** (Bosco's lab, 20 Nov) with one command, `bash infra/deploy.sh`.
- **About 20 AWS services, all serverless and pay-per-use, defined as code:** AWS CDK (Python) → CloudFormation, 5 stacks: `FoodChainData`, `FoodChainApp`, `FoodChainPipeline`, `FoodChainAlerts`, `FoodChainRefresh`.
- **About $1.5 a month while deployed,** plus cents per use. Nothing is always on.

## What runs where

| Need | AWS | Notes |
|---|---|---|
| Website, API, AI agent | **Lambda** container images + **function URLs** (Lambda Web Adapter) | Next.js and FastAPI; HTTPS out of the box; auto scaling per request |
| Data lake | **S3** (`raw/ clean/ features/ models/ staging/ tables/`) | Encrypted, TLS-only, public access blocked, `raw/` expires after 90 days |
| SQL over the lake | **Glue Data Catalog + Athena** | Workgroup capped at 1 GB per query |
| Monthly price refresh | **Step Functions** + Lambda, **EventBridge** schedule | Ingest → validate → publish; retries; **SNS** alert if not published |
| Weekly product refresh | **ECS Fargate** task in its own **VPC** (public subnets, no NAT) | Reads only the Spain rows of the 7.9 GB Open Food Facts dump; staging → validate → publish |
| Price alerts | **DynamoDB** (on-demand, TTL) + **SQS** with a **DLQ** + **SNS** | Triggered by an EventBridge rule on the price refresh's `SUCCEEDED` event |
| Watchlist login | **Cognito** user pool, hosted login, OAuth2 code flow + PKCE, JWT | #100–#106; see "Security" |
| Model training | **SageMaker** training jobs (CPU) | C1 linker and C7 Ingredient BERT launchers; C7 trained for real |
| Secrets | **Secrets Manager** | LLM keys, Cognito settings; never in code or templates |
| Images | **ECR** | 4 images, tagged with the git commit |
| Operations | **CloudWatch** logs, metrics, alarms, dashboard, Logs Insights | RED + saturation dashboard, log metric filters (#94) |
| Infrastructure | **CloudFormation** (from CDK) | `deploy.sh`, `status.sh`, `teardown.sh` |

## Evidence

| What | Result | When |
|---|---|---|
| Full deploy, demo account (Jordi's lab) | 5 stacks updated, all pages 200 in `/en` and `/es` | 20 Nov (`d67189c`, then `837de3d` and `42d2540`) |
| **Fresh deploy, second account** (Bosco's lab) | All 5 stacks `CREATE_COMPLETE` from the same repo ([screenshot](figures/cloud/cloudformation-stacks.png)) | 20 Nov |
| **Step Functions price refresh** | ✅ **Succeeded in 22 s:** ingest 17 s → validate 2 s (valid: new Oct 2026 prices, 5,678 rows vs 5,670 live) → publish 2 s | 20 Nov |
| **Load test** (`infra/load_test.py`, 40 requests per endpoint, 4 in parallel) | ✅ **200 requests, 0 errors.** Warm p50: API 0.36–0.48 s, website 0.82–1.09 s. Max 6.6–8.7 s = new Lambda instances cold-starting while scaling (table below) | 20 Nov |
| **Fargate product refresh, first run** | ❌ Failed after 2.5 min: Hugging Face **HTTP 429** (anonymous rate limit on AWS IPs). **Staging held:** nothing was published and the site was unaffected. Fix: HF token from Secrets Manager + retries (#93) | 20 Nov |
| **Fargate product refresh, after the fix** (#109) | ✅ **Ran end to end on AWS in 2 min 46 s:** downloaded the 7.7 GB dump from Hugging Face with the token, updated the S3 mirror, then Spain subset 37 s → ingredients 13 s → exposure 8 s → validation. ⛔ **Validation refused to publish, correctly:** exposure fell from 47,557 to 42,285 rows (>10%). We checked why: about 3,500 Spanish products (e.g. Mercadona, Lidl, Carretilla, edited in 2026) are **missing from that day's Hugging Face export but still on openfoodfacts.org**, so the export was incomplete. The live tables kept the last good version (4 Oct dump) | 21 Nov |
| **SageMaker training job, C7** (Bosco's lab) | First try failed on library versions (fixed in #87); the retry **completed in 34 min**, top-1 28.2% vs 15.1% for the best baseline ([screenshot](figures/cloud/sagemaker-training-jobs.png)) | 20 Nov |
| **Observability** (#94) | `AgentAnswers`, `AgentAnswerMs`, `AgentToolCalls{Tool}` metrics appear after one agent question; the saved "Agent tool usage" query returns rows. X-Ray is blocked by the lab (see limitations) | 20 Nov |
| **AI agent through the deployed API** | Uses the new tools on AWS (e.g. "How can I make Nocilla healthier?" → search → product → `reformulate` → substitutes, answered in Spanish). Offline eval: **97% task success (29/30)**. 24 of the questions were used during development; the 6 new ones all pass | 20 Nov |
| **Watchlist login, end to end on AWS** | ✅ Sign-up on Cognito's hosted page → e-mail code → back to the product page logged in → "Watch" saved in DynamoDB with the **token's e-mail** as subscriber. Without a token, or with a fake one, `/watchlist` answers **401** | 21 Nov |
| Automated tests | **322 tests**, 39 of them on the infrastructure templates (checked for **no IAM**, LabRole, schedules, alarms, Cognito) | 20 Nov |

**Load test, warm functions** (20 Nov 17:51):

| Endpoint | p50 | p90 | max | errors |
|---|---|---|---|---|
| API `GET /health` | 0.36 s | 0.39 s | 0.42 s | 0 |
| API `GET /products/search` | 0.46 s | 0.55 s | 6.58 s | 0 |
| API `POST /scenario` (cocoa +40%) | 0.48 s | 0.51 s | 0.56 s | 0 |
| Website home | 1.09 s | 1.23 s | 2.10 s | 0 |
| Website scenario page | 0.82 s | 1.43 s | 8.74 s | 0 |

A cold start (the first request after idle) takes about **10–17 s** per page, because the API loads its tables into memory.

## Costs

The Learner Lab panel showed **$0 of $50** on 20 Nov. It lags 8–12 h, so the day's deploys and runs were not counted yet.
Estimated from AWS prices:

| Item | Cost |
|---|---|
| ECR images (4, ~2.5 GB) | ~$0.25 / month |
| Secrets Manager (2 secrets) | $0.80 / month |
| CloudWatch alarms (~7) | ~$0.70 / month |
| S3 (~130 MB), DynamoDB (on-demand), SQS, SNS, Step Functions, Athena, Cognito (free tier) | ~$0 |
| Lambda | $0 idle; the 200-request load test cost fractions of a cent |
| Fargate | ~$0.12 per hour of task (2 vCPU / 8 GB): ~$0.05 per weekly run |
| SageMaker | ~$0.12 for the C7 job (`ml.c5.xlarge` at $0.204/h, 2,022 billable seconds) |
| **Total while deployed** | **≈ $1.5 / month + cents per run** |

Why it's cheap: **no always-on resources**, and that rule was decided on purpose. No EC2, RDS, NAT gateway, load
balancer or SageMaker endpoint. Everything is torn down after the final demo with `infra/teardown.sh`.

## Proposal (14 Oct) vs delivered

| Proposed | Delivered | Note |
|---|---|---|
| Lambda (API, website, workers) | ✅ | 6 container functions |
| S3 data lake | ✅ | Zoned, encrypted, lifecycle |
| EventBridge scheduled ingestion | ✅ | Monthly prices, weekly products, event rule for alerts |
| Step Functions publish workflow (validate → publish, keep the last good version) | ✅ | Ran on AWS in 22 s |
| SNS alerts | ✅ | Refresh not published, alerts stuck in the DLQ |
| SQS + dead-letter queue | ✅ | `foodchain-alerts` + DLQ (3 tries) + alarm |
| DynamoDB | ✅ | Watchlists, on-demand + TTL |
| ECS Fargate product refresh | ✅ pipeline | Runs end to end on AWS in under 3 min (#109). The 21 Nov run was blocked by validation (incomplete upstream export), so **no new data was published**: products are still from the 4 Oct dump |
| SageMaker training jobs | ✅ | C7 trained on AWS (34 min) |
| Athena + Glue | ✅ | |
| Secrets Manager | ✅ | |
| CloudWatch logs, alarms, dashboard | ✅ | Plus RED, log metric filters, Logs Insights (#94) |
| Infrastructure as code | ✅ | CDK → CloudFormation, two accounts |
| Cognito | ✅ (#100–#106) | Watchlist login with OAuth2 + PKCE + JWT, tested end to end on AWS (21 Nov) |
| API Gateway | ➖ | Function URLs instead (HTTPS, no extra service) |

## Security

- **Data:** S3 encrypted and TLS-only, with public access blocked; secrets only in Secrets Manager. An infra test fails if a key appears in a template.
- **Network:** the Fargate security group is outbound-only; the website calls the API server-side.
- **Identity, as far as the lab allows:** every service runs as the pre-created **LabRole** (we can't create roles). Where possible, access goes through resource policies (EventBridge → Lambda permission, ECR pull policy). Tests fail on any IAM resource.
- **Users** (#100–#106): watchlist login with **Cognito**: OAuth2 authorization code + PKCE, the ID token in an httpOnly cookie, and **the API validates the JWT** (signature, issuer, audience, expiry, verified e-mail). Each user sees and deletes only their own alerts. Redirects after login are restricted to same-site paths.
- **Data integrity:** both refresh pipelines write to `staging/`, validate, and only then publish. This was proven twice on AWS: the Hugging Face 429 on 20 Nov, and an incomplete Hugging Face export (about 3,500 products missing) blocked on 21 Nov.

## Challenges and limitations

- **Learner Lab blocked standard tooling.** `cdk deploy` needs bootstrap roles we can't create, so CDK synthesises templates and `aws cloudformation deploy` deploys them. Every service shares the broad **LabRole** instead of least-privilege roles.
- **Services we couldn't use:** **Bedrock** (external LLM instead, Groq with Gemini as fallback, behind one interface), **CloudFront / WAF** (the function URLs are public and WAF can't attach to them), **X-Ray** (even reading traces is denied; tracing stays enabled in code and Logs Insights over `@duration` covers timing).
- **10 concurrent Lambda executions per account:** the pipeline steps run one at a time; a live audience demo must stay within it.
- **Cold starts (10–17 s)** after idle: we warm the site before demos.
- **A CloudFormation dependency cycle** (the Cognito callback needs the web URL, the web needs the API URL, the API needs the client id) was solved by moving the Cognito ids into a secret read at runtime.
- **External data sources fail:** a Hugging Face 429 on AWS IPs, DuckDB's remote read failing from AWS, an **incomplete Hugging Face export**, and the World Bank blocking Python's default User-Agent. The fixes are retries, a token, downloading with `huggingface_hub`, an S3 mirror and explicit headers. Staging + validation means a bad upstream file never reaches users.
- **Tooling surprises:** in WSL, Docker's Windows credential helper broke the ECR login mid-deploy (worked around with a temporary `DOCKER_CONFIG`); DuckDB 2.0 broke our queries (pinned below 2).
- **The S3 mirror holds the incomplete 21 Nov export.** If Hugging Face fails next week, the fallback is that same file; validation would block it again, so the site stays safe, but the products wouldn't refresh until a complete export appears.
- **Session credentials expire (~4 h),** so there's no continuous deployment; deploys are one manual command. CI on every PR (tests, `cdk synth`, web build and a Trivy security scan) is live since #104.

## Outside Learner Lab, we would

- give each function its **own least-privilege IAM role**;
- put **CloudFront + WAF** in front of the site;
- use **Bedrock** with Guardrails for the agent;
- turn on **X-Ray**;
- add a **CD pipeline** with OIDC credentials (no long-lived keys);
- use **provisioned concurrency** for the API to remove cold starts during demos.
