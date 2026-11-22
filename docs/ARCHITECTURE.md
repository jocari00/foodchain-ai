# FoodChain AI on AWS: architecture

How the system is built on AWS, resource by resource. Everything here is defined as code in `infra/stacks/`
(AWS CDK, Python) and deployed with one command, `bash infra/deploy.sh`. Region **us-east-1**, AWS Academy
Learner Lab: every service runs as the pre-created IAM role **`LabRole`**, and no IAM roles or policies are created.
Drawn from main at `1dd81a8` (20 Nov 2026). Costs and evidence: [CLOUD_REPORT.md](CLOUD_REPORT.md).

## How it works, in short

1. **Serving.** A user opens the website, a Next.js app in a Lambda container with a public HTTPS function URL.
   It calls the API (FastAPI, also a Lambda container), which loads the product and exposure tables from the S3 data
   lake into memory and runs the models. The AI agent in the API calls an external LLM (Groq, Gemini as fallback);
   the keys are read from Secrets Manager at run time. Watchlists are stored in DynamoDB, behind a **Cognito login**:
   the user signs in on Cognito's hosted page, and the API checks the resulting JWT on every watchlist call.
2. **Fresh prices, validated.** Each month a Step Functions workflow downloads World Bank and Eurostat prices into a
   `staging/` area, validates them, and only then publishes them to the live tables. If validation fails or a step
   crashes, the live data stays as it was and SNS sends an alert.
3. **Fresh products, validated.** Each week an ECS Fargate task reads only the Spanish rows of the 7.9 GB Open Food
   Facts dump (too long a job for Lambda's 15 minutes), rebuilds the ingredient and exposure tables, validates them
   and publishes them, with the same staging rule.
4. **Alerts.** When a price refresh is published, an EventBridge rule runs a Lambda that checks the watchlists and
   puts one message per alert on an SQS queue. Another Lambda sends them through SNS; a message that fails 3 times
   goes to a dead-letter queue, which raises an alarm.
5. **Operations.** CloudWatch keeps the logs, an error alarm per function and a dashboard. Glue and Athena give SQL
   over the data lake. SageMaker training jobs (CPU) are launched from a laptop and write the model to S3: C7 Ingredient BERT was trained this way (20 Nov, 34 min, ~$0.12); the other models were trained locally on CPU.
6. **Deploy.** From a laptop with fresh lab credentials: CDK writes the CloudFormation templates, the images are
   pushed to ECR, the data is uploaded to S3, and CloudFormation deploys the five stacks in order.

Nothing runs all the time: every service is pay-per-use, about $1.30 a month while deployed, plus cents per use.

## Overview: the five stacks

```mermaid
flowchart LR
  user(["User's browser"])
  dev(["Team laptop<br/>infra/deploy.sh"])
  ext(["External: Groq / Gemini LLM,<br/>World Bank, Eurostat,<br/>Hugging Face OFF dump"])

  subgraph aws["AWS account · us-east-1 · every resource runs as LabRole"]
    app["FoodChainApp<br/>website + API on Lambda, Cognito login,<br/>monthly ingest, alarms, dashboard"]
    data["FoodChainData<br/>S3 data lake, Glue, Athena"]
    pipe["FoodChainPipeline<br/>Step Functions validated<br/>price refresh, SNS"]
    alerts["FoodChainAlerts<br/>DynamoDB watchlist,<br/>SQS + dead-letter queue"]
    refresh["FoodChainRefresh<br/>Fargate weekly product<br/>refresh, own VPC"]
    shared["Shared, outside the stacks<br/>ECR images, Secrets Manager,<br/>SageMaker training jobs"]
  end

  user -->|HTTPS| app
  app --> data
  app --> alerts
  pipe --> data
  pipe -->|SUCCEEDED event| alerts
  refresh --> data
  app --> ext
  pipe --> ext
  refresh --> ext
  dev -->|CloudFormation| aws
  dev --> shared
  shared --> app
```

## 1. Serving path: website, API, agent, login

```mermaid
flowchart TB
  user(["Browser"])

  subgraph appstack["FoodChainApp"]
    web["λ Web · Next.js standalone<br/>container, 1 GB, timeout 60 s<br/>public function URL<br/>ID token in httpOnly cookie"]
    api["λ Api · FastAPI + agent<br/>container, 2 GB, timeout 60 s<br/>public function URL<br/>/tmp: LLM cache"]
    cognito["Cognito user pool foodchain-users<br/>e-mail sign-up + verification<br/>hosted login page<br/>app client: code flow + PKCE"]
    alarms["CloudWatch<br/>error alarms + dashboard FoodChainAI<br/>agent metric filters"]
  end

  subgraph datastack["FoodChainData"]
    s3[("S3 data lake · private, encrypted, SSL only<br/>clean/ · features/ · models/")]
  end

  subgraph alertstack["FoodChainAlerts"]
    ddb[("DynamoDB foodchain-watchlist<br/>key: commodity + subscriber<br/>on-demand, TTL expires_at")]
  end

  secret["Secrets Manager<br/>foodchain/llm-api-keys<br/>foodchain/auth-config"]
  ecr["ECR<br/>foodchain-web · foodchain-api"]
  llm(["Groq LLM<br/>Gemini fallback"])

  user -->|HTTPS| web
  user -->|"sign in / sign up"| cognito
  web -->|"code → tokens (PKCE)"| cognito
  api -->|"public keys (JWKS)"| cognito
  web -->|"server-side calls, API_URL"| api
  api -->|"read tables + model files<br/>DuckDB httpfs"| s3
  api -->|"read keys + Cognito ids"| secret
  api -->|"/agent/chat tool loop"| llm
  api -->|"/watchlist, only with a valid JWT"| ddb
  ecr -.->|image pull| web
  ecr -.->|image pull| api
  alarms -.-> web
  alarms -.-> api
```

The browser only talks to the website (and to Cognito's login page); the website calls the API from the server.
Everything is public to read except the watchlist, which needs a login. The first request after idle
is a cold start (10–17 s on the final deploy, loading tables into memory); warm requests take well under a second.
The account allows at most **10 Lambda executions at once**, shared by every function above and below.

### The watchlist login (Cognito, OAuth2 + JWT)

```mermaid
sequenceDiagram
  actor U as User
  participant W as λ Web
  participant C as Cognito hosted login
  participant A as λ Api
  participant D as DynamoDB

  U->>W: press "Watch" (not logged in)
  W->>U: redirect to Cognito, with state + PKCE challenge
  U->>C: sign up or sign in (e-mail code on first sign-up)
  C->>W: redirect to /auth/callback with a one-time code
  W->>C: exchange code + PKCE verifier for tokens
  C-->>W: ID token (JWT, RS256)
  W->>U: keep the token in an httpOnly cookie
  U->>W: watch "sugar, 10%"
  W->>A: POST /watchlist, Authorization: Bearer ID token
  A->>A: check signature (JWKS), issuer, audience, expiry, verified e-mail
  A->>D: store the watch, subscriber = the token's e-mail
  A-->>W: 200 (no or bad token → 401)
```

- **No secret in the browser:** the app client is public and uses PKCE; the browser never sees the token (httpOnly
  cookie), and redirects after login only go to paths on this site (no open redirects).
- **The API trusts only the token:** each user sees and deletes only their own watches. Unknown signing keys trigger
  at most one JWKS refetch a minute. Code: `web/lib/auth.ts`, `web/app/auth/`, `api/auth.py`.
- **No IAM needed:** e-mails come from Cognito's default sender; the Cognito ids reach the API through the secret
  `foodchain/auth-config`, which also avoids a CloudFormation dependency cycle (web URL ↔ client ↔ API).

## 2. Data refreshes and alerts

```mermaid
flowchart TB
  wb(["World Bank Pink Sheet<br/>Eurostat HICP"])
  hf(["Hugging Face<br/>Open Food Facts dump, 7.9 GB"])

  subgraph appstack["FoodChainApp"]
    ruleM["EventBridge MonthlyIngest<br/>cron 06:00 UTC, day 20 · enabled"]
    ingest["λ Ingest · container<br/>1 GB, 5 min, 1 retry"]
  end

  subgraph pipestack["FoodChainPipeline"]
    ruleP["EventBridge MonthlyRefresh<br/>cron 06:00 UTC, day 20 · disabled until switched"]
    subgraph sfn["Step Functions foodchain-price-refresh · timeout 30 min"]
      s1["Ingest → staging/"] --> s2["Validate"] --> s3c{"valid?"}
      s3c -->|yes| s4["Publish → clean/ + tables/"]
    end
    steps["λ PipelineSteps<br/>same image, 1 GB, 5 min<br/>2 retries per step, 30 s backoff"]
    snsP["SNS topic Alerts<br/>e-mail subscription optional"]
    alarmP["Alarm RefreshFailed"]
  end

  subgraph refreshstack["FoodChainRefresh"]
    ruleW["EventBridge WeeklyRefresh<br/>Mondays 04:00 UTC · disabled until switched"]
    subgraph vpc["VPC · 2 public subnets us-east-1a/b · no NAT gateway"]
      task["ECS Fargate task foodchain-off-refresh<br/>cluster foodchain · 2 vCPU, 8 GB<br/>public IP, outbound-only security group<br/>off_spain → ingredients → exposure<br/>staging → validate → publish"]
    end
    logs["CloudWatch Logs<br/>/foodchain/off-refresh, 1 week"]
  end

  subgraph alertstack["FoodChainAlerts"]
    ruleA["EventBridge AfterPriceRefresh<br/>on Step Functions SUCCEEDED"]
    check["λ CheckWatchlists<br/>512 MB, 120 s"]
    ddb[("DynamoDB<br/>foodchain-watchlist")]
    q["SQS foodchain-alerts<br/>visibility 180 s"]
    dlq["SQS foodchain-alerts-dlq<br/>after 3 failed receives, kept 14 days"]
    send["λ SendAlerts · 512 MB, 30 s<br/>batch 10, max 2 at a time"]
    snsA["SNS AlertTopic"]
    alarmA["Alarm AlertsStuck"]
  end

  s3[("S3 data lake<br/>staging/ · clean/ · features/ · tables/")]
  glue["Glue crawler foodchain-tables<br/>→ database foodchain"]
  athena["Athena workgroup foodchain<br/>1 GB cap per query"]

  ruleM --> ingest
  ingest --> wb
  ingest --> s3
  ruleP --> s1
  s1 & s2 & s4 -.->|invoke| steps
  steps --> wb
  steps --> s3
  s3c -->|"no, or a step failed"| snsP
  alarmP --> snsP
  ruleW --> task
  task --> hf
  task --> s3
  task -.-> logs
  sfn -->|SUCCEEDED| ruleA
  ruleA --> check
  check --> ddb
  check --> q
  q --> send
  q -->|3 failures| dlq
  send --> snsA
  dlq --> alarmA --> snsA
  s3 -->|tables/| glue --> athena
```

- **Two monthly price paths exist on purpose.** `MonthlyIngest` (FoodChainApp) is the original direct ingestion and
  is the live schedule. `MonthlyRefresh` (FoodChainPipeline) is the validated replacement; it is created disabled
  and switched on with `-c pipeline_schedule=on` once it has run on AWS. It succeeded on 20 Nov (22 s: ingest 17 s,
  validate 2 s, publish 2 s).
- **The weekly product refresh** is also created disabled (`-c off_schedule=on`) and run by hand with the
  `RunTaskCommand` stack output. On 20 Nov it failed when Hugging Face rate-limited AWS addresses; staging kept the
  live data untouched. *Pending:* a Hugging Face token from Secrets Manager plus retries (Martí, #88).
- **Alerts reach the alerts stack by name.** The rule matches the state machine `foodchain-price-refresh` by its
  ARN instead of a cross-stack reference, so the pipeline stack can be updated or deleted on its own.

## 3. Deploy and training, from a laptop

```mermaid
flowchart LR
  subgraph laptop["Team laptop · fresh Learner Lab credentials"]
    deploy["infra/deploy.sh"]
    synth["1 · CDK synth<br/>bootstrap-free templates"]
    upload["2 · upload_data.sh<br/>clean/ features/ models/"]
    secretp["3 · put_llm_secret.py<br/>keys from .env"]
    push["4 · push_images.sh<br/>docker buildx linux/amd64"]
    smjob["models/*/sagemaker_job.py"]
  end

  cfn["CloudFormation<br/>FoodChainData → App → Pipeline<br/>→ Alerts → Refresh"]
  s3[("S3 data lake")]
  secret["Secrets Manager<br/>foodchain/llm-api-keys"]
  ecr["ECR · foodchain-api, -web,<br/>-ingest, -off<br/>repo policy: Lambda may pull"]
  sm["SageMaker training job<br/>CPU only: ml.m5 / ml.c5<br/>runtime cap 1 h, no spot, no VPC<br/>AWS PyTorch 2.1 CPU image"]

  deploy --> synth --> cfn
  deploy --> upload --> s3
  deploy --> secretp --> secret
  deploy --> push --> ecr
  smjob -->|"code tarball + input manifest"| s3
  smjob -->|create_training_job| sm
  sm -->|"read clean/ · write model"| s3
```

- `cdk deploy` does not work in Learner Lab (it needs `iam:PassRole` on bootstrap roles), so CDK only writes the
  templates and `aws cloudformation deploy` deploys them. CDK assets are unavailable for the same reason, which is
  why images are built and pushed by script and referenced by tag.
- The same command deployed the full system into a second teammate's lab on 20 Nov with no manual fixes (the
  reproducibility check). `infra/teardown.sh` removes everything, bucket last.
- SageMaker launchers exist for the C1 linker and C7 Ingredient BERT; the C7 job ran on 20 Nov in the second lab (ml.c5.xlarge, 10 epochs, 2,022 billable seconds, ~$0.12, top-1 28.2% vs 15.1% for the best baseline). Training jobs are not part of a stack: they
  are started on demand from a laptop and stop by themselves.

## AWS services used

| AWS service | What it is | What it does in FoodChain AI |
|---|---|---|
| **Amazon S3** | Object storage for files of any size | The **data lake**: every data table (products, ingredients, prices, exposure) and trained model, in `raw/`, `clean/`, `features/`, `models/`. New data lands in `staging/` and is published only after checks. Private, encrypted, HTTPS-only |
| **AWS Lambda** | Runs code on demand, billed per request; nothing runs while idle | The **website** (Next.js) and the **API** (FastAPI with the models and the AI agent), plus the small jobs: monthly price download, price-refresh steps, watchlist alert checker and sender |
| **Lambda function URLs** | A public HTTPS address for a Lambda | The public links of the website and the API, instead of CloudFront or API Gateway |
| **Amazon ECR** | Private registry for container images | Stores the 4 images (`foodchain-api`, `-web`, `-ingest`, `-off`) that Lambda and Fargate run |
| **Amazon EventBridge** | Scheduler and event router | Starts jobs on a timer (monthly prices on the 20th at 06:00 UTC; weekly products on Mondays) and reacts to events: a successful price refresh triggers the watchlist alerts |
| **AWS Step Functions** | Multi-step workflows with retries and branching | The **validated price refresh**: download → validate → publish only if valid; otherwise the old data stays live and an alert goes out (22 s on 20 Nov) |
| **Amazon ECS on Fargate** | Runs a container without servers, paid only while it runs | The **weekly product refresh**: reads the Spanish rows of the 7.9 GB Open Food Facts dump, too long for Lambda's 15-minute limit |
| **Amazon VPC + security group** | A private network and its firewall rules | A small network for the Fargate task: 2 public subnets, **no NAT gateway** (hourly cost avoided), outbound-only traffic |
| **Amazon DynamoDB** | Key-value database, billed per request | The **watchlists** (who watches which commodity); $0 while idle, entries can expire on their own |
| **Amazon SQS** | Message queue | The **alerts to send**, one message each; after 3 failed tries a message goes to a **dead-letter queue**, so no alert is silently lost |
| **Amazon SNS** | Notifications (e-mail and more) | **Alerts to the team** (a price refresh rejected, alerts stuck) and to users (watchlist alerts) |
| **Amazon CloudWatch** | Logs, metrics, alarms, dashboards | All logs; an error **alarm** per function; the `FoodChainAI` **dashboard** with golden signals (#94); log **metric filters** for the agent (tool calls, answers, answer time, LLM errors); saved Logs Insights queries |
| **AWS X-Ray** | Traces a request across services | Tracing is on for the API Lambda (#94), but Learner Lab denies reading traces: documented as a lab limitation |
| **AWS Glue Data Catalog** | Catalog of tables over files in S3 | A crawler registers the data-lake tables so they can be queried with SQL |
| **Amazon Athena** | SQL directly on files in S3, paid per data scanned | Ad-hoc analysis of the data lake, capped at 1 GB scanned per query |
| **AWS Secrets Manager** | Secure storage for passwords and API keys | The **LLM API keys** (Groq, Gemini) and the Hugging Face token, plus the Cognito login settings, read at run time, never in code |
| **Amazon Cognito** | User sign-up and login (OAuth2 / OpenID Connect) | The **watchlist login** (#100–#106): a user pool with e-mail sign-up, the hosted login page, and a PKCE app client; the API checks each user's ID token (JWT) and only shows their own alerts |
| **Amazon SageMaker** | Managed machine-learning training and hosting | **Training jobs** on CPU: C7 Ingredient BERT trained in 34 min for ~$0.12 (20 Nov). No always-on endpoints, on purpose |
| **AWS CloudFormation** | Creates and updates resources from a template | Deploys the **5 stacks** (Data, App, Pipeline, Alerts, Refresh) in order; one script tears them down |
| **AWS CDK** | Writes CloudFormation templates in Python | The whole infrastructure as Python code in `infra/stacks/`, **without bootstrap** (the lab blocks the roles bootstrap creates) |
| **AWS IAM (LabRole)** | Permissions: who may do what | Every resource uses the lab's single pre-made role, **LabRole**; Learner Lab forbids creating roles |

**Not used, and why:** Bedrock, Amplify and CloudFront are not available in Learner Lab (so: an external LLM, a
website on Lambda, function URLs). **Cognito is available and used** for the watchlist login (#100–#106), so
the earlier "no login on the API" limitation is gone. API Gateway isn't needed: function URLs give HTTPS, and the
API validates the JWT itself. EC2, RDS, NAT gateways and SageMaker endpoints are always on, which breaks the
pay-per-use rule.

## Evidence: the second lab on 20 Nov

Screenshots from the reproducibility deploy in Bosco's Learner Lab (account details cropped out).

**All five stacks deployed by `infra/deploy.sh`** (CloudFormation; the sixth stack is Learner Lab's own):

![CloudFormation: the five FoodChain stacks in CREATE_COMPLETE](figures/cloud/cloudformation-stacks.png)

**C7 Ingredient BERT trained as a SageMaker job:** the first try failed on library versions (2 minutes,
fixed in #87), the retry completed in 34 minutes (top-1 28.2% vs 15.1% for the best baseline):

![SageMaker: the failed first try and the completed training job](figures/cloud/sagemaker-training-jobs.png)

**CloudWatch dashboard `FoodChainAI`:** invocations, errors and p90 duration of the three FoodChainApp Lambdas
during the checks (the version before #94, which added the RED / golden-signals dashboard):

![CloudWatch dashboard FoodChainAI](figures/cloud/cloudwatch-dashboard.png)

**The live site** (final version, `/en/scenario`): cocoa +40% → +2.4% on the Spanish chocolate shelf after 12 months,
and the 2024 backtest (trained on 2015–2023 only: +14.5% predicted vs +30.7% actual):

![Live site: the cocoa +40% scenario and the 2024 backtest](figures/cloud/live-site-scenario.png)

## Resources per stack

| Stack | Resources |
|---|---|
| `FoodChainData` | S3 bucket (block public access, S3-managed encryption, SSL only, `raw/` expires after 90 days); Glue database `foodchain` and crawler `foodchain-tables` over `tables/`; Athena workgroup `foodchain` (results in `athena-results/`, 1 GB scan cap per query) |
| `FoodChainApp` | Lambda `Api` (container `foodchain-api`, 2 GB, 60 s) and `Web` (container `foodchain-web`, 1 GB, 60 s), each with a public function URL; Lambda `Ingest` (container `foodchain-ingest`, 1 GB, 5 min) on EventBridge rule `MonthlyIngest`; 3 CloudWatch error alarms; dashboard `FoodChainAI` (invocations, errors, p90 duration); Cognito user pool `foodchain-users` with hosted login domain and app client `foodchain-web` (code flow + PKCE); secret `foodchain/auth-config` |
| `FoodChainPipeline` | Step Functions state machine `foodchain-price-refresh` (ingest → validate → choice → publish, alerts on failure, 30 min timeout); Lambda `PipelineSteps` (`foodchain-ingest` image, other handler, 1 GB, 5 min); SNS topic `Alerts`; alarm `RefreshFailed`; EventBridge rule `MonthlyRefresh` (disabled by default) |
| `FoodChainAlerts` | DynamoDB table `foodchain-watchlist` (on-demand, TTL); SQS queue `foodchain-alerts` and dead-letter queue `foodchain-alerts-dlq` (3 receives, 14 days); Lambdas `CheckWatchlists` and `SendAlerts` (`foodchain-ingest` image, 512 MB); SNS topic `AlertTopic`; alarm `AlertsStuck`; EventBridge rule `AfterPriceRefresh` |
| `FoodChainRefresh` | VPC with 2 public subnets and no NAT gateway; outbound-only security group; ECS cluster `foodchain`; Fargate task definition `foodchain-off-refresh` (2 vCPU, 8 GB, `foodchain-off` image); log group `/foodchain/off-refresh` (1 week); EventBridge rule `WeeklyRefresh` (disabled by default) |
| Outside the stacks | ECR repositories `foodchain-api`, `foodchain-web`, `foodchain-ingest`, `foodchain-off` (created by `push_images.sh`); secret `foodchain/llm-api-keys` (created by `put_llm_secret.py`); SageMaker training jobs (started by `models/*/sagemaker_job.py`); IAM role `LabRole` (pre-created by Learner Lab) |

## Learner Lab rules that shaped this design

| Rule | Design choice |
|---|---|
| No IAM roles or policies can be created | Every resource uses `LabRole`; EventBridge invokes Lambda through resource policies; bootstrap-free CDK |
| No Bedrock, Amplify or CloudFront | External LLM with keys in Secrets Manager; website on Lambda with a function URL. Cognito *is* available: used for the watchlist login |
| At most 10 concurrent Lambda executions | Pipeline steps run one at a time; the SQS consumer runs at most 2 at a time; the load test uses at most 4 parallel requests |
| SageMaker: CPU instances only | Small models; training jobs on ml.m5 / ml.c5 with a 1-hour cap |
| Hard credit cap; exceeding a limit can delete the account | Pay-per-use only: no EC2, RDS or NAT gateways; schedules created disabled until tested; one-command teardown |
