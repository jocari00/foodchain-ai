# Cloud Solutions syllabus → FoodChain AI

For each session of the course: what it teaches, how FoodChain AI uses it, and where to find it. Read alongside
[`CLOUD_REPORT.md`](CLOUD_REPORT.md). The slides are the professor's and stay outside the repo; this file only
summarises session topics.

Legend: ✅ used, with the file or resource · 🟡 partly used · ➖ deliberately not used (reason given) · 🔨 gap being
closed before 24 Nov (issue on board #60).

| # | Session | What we use | Where |
|---|---|---|---|
| 02 | Networking | 🟡 | Fargate VPC (below); all traffic is HTTPS |
| 03 | Security | 🟡 | Encryption, secrets, segmentation (below) |
| 04 | Authentication & authorization | ✅ | Cognito login (OAuth2 + PKCE, JWT checked by the API); least privilege limited to LabRole (below) |
| 05 | Cloud services I: VPC, IAM, security groups, compute, load balancing | 🟡 | VPC + SG for Fargate; serverless instead of EC2/ALB |
| 06 | Cloud services II: S3, databases, serverless, Step Functions, EventBridge, SQS, SNS, API Gateway | ✅ | Almost every service in the session |
| 10–11 | Data processing: pipelines, data lake, governance zones, catalog, Parquet, batch vs streaming | ✅ | S3 data lake, Glue catalog, Athena, Parquet |
| 12 | Data processing for ML: lifecycle, labelling, MLOps | ✅ | 10 models with baselines, LLM labelling, evaluation |
| 14 | Observability: CloudWatch metrics, alarms, logs, CloudTrail, golden signals/RED, X-Ray | ✅ | RED + saturation dashboard, log metric filters, Logs Insights queries (#94); X-Ray blocked by the lab |
| 15 | Infrastructure as code: CloudFormation, Terraform | ✅ | AWS CDK (Python) → CloudFormation |
| 16 | GitOps: CI/CD, GitHub Actions, SAST (Trivy) | ✅ | GitHub Actions CI + Trivy on every PR (#104, live); CD not possible (below) |
| 17 | SageMaker: training, deployment, monitoring | 🟡 | Training jobs (C1, C7); no endpoints, on purpose |
| 18 | Generative AI: foundation models, RAG, guardrails, agents, evaluation | ✅ | LLM agent with tools (C10), eval set, refusal rules |
| Lab 1 | Public cloud intro (Learner Lab, RDS) | ✅ | The whole project runs in Learner Lab |

## Session by session

### 02 Networking
- **Used:** the Fargate task runs in its own **VPC** with **2 public subnets in 2 AZs**. It has **no NAT gateway**: the task gets a public IP, which saves the hourly NAT cost. Its **security group is outbound-only**: nothing can connect in (`infra/stacks/refresh_stack.py`). Everything public is **HTTPS** (Lambda function URLs, S3 with `enforce_ssl`), and DNS comes from AWS-managed endpoints.
- **Not used:** private subnets, NAT, VPC endpoints, our own domain. Lambdas run outside a VPC, so there is no network to manage and no NAT to pay for (Learner Lab, pay-per-use rule).

### 03 Security
- **Encryption at rest:** the S3 bucket uses SSE-S3 (`infra/stacks/data_stack.py`). Secrets Manager encrypts the LLM keys.
- **Encryption in transit:** HTTPS only, with an S3 bucket policy that denies non-TLS requests.
- **Secrets never in code or templates:** the LLM keys live in **Secrets Manager**, the API reads them at runtime (`api/config.py`), and an infra test checks that no key appears in the template.
- **Minimum exposure (firewall idea):** the S3 bucket blocks all public access; the Fargate security group is outbound-only; the website calls the API **server-side**, so the browser never talks to the API directly (`web/app/api/chat/route.ts`).
- **Resource isolation, microservices:** web, API, ingestion, pipeline steps and alerts are **separate functions and stacks**. Each can fail or be redeployed alone.
- **Defence in depth for data:** a refresh writes to `staging/`, then **validate** runs, then **publish** (Step Functions #62, Fargate #63). A bad download can't corrupt the live tables. This happened for real on 20 Nov: a Hugging Face 429 stopped the Fargate run and the site was unaffected.
- **Gap (documented):** the function URLs are public, with no WAF. AWS WAF can't attach to function URLs, and CloudFront and API Gateway in front are outside our Learner Lab setup.

### 04 Authentication and authorization
- **Users: OAuth2 + JWT with Cognito** (#100–#106, tested end to end on AWS on 21 Nov):
  - a user pool with e-mail sign-up and verification, and the **hosted login** page;
  - a public app client using the **authorization-code flow with PKCE**; the web keeps the **ID token in an httpOnly cookie**;
  - the API validates the **JWT** (signature against the pool's JWKS, issuer, audience, expiry, `token_use`, verified e-mail) in `api/auth.py`;
  - **authorization:** each user only sees and deletes their own watches (subscriber = the token's e-mail);
  - redirects after login are restricted to same-site paths.
- **Least privilege, limited by the lab:** we may not create IAM roles, so every service uses the pre-created **LabRole**, which is broader than least privilege. We compensate with **resource policies**: EventBridge invokes Lambda via `AWS::Lambda::Permission`, and the ECR repositories allow Lambda pulls only. An infra test fails if any IAM resource appears in a template.

### 05 Cloud services I: VPC, IAM, security groups, compute, load balancing, auto scaling
- **VPC, security groups:** see 02.
- **IAM:** see 04.
- **Compute: serverless instead of EC2.** Lambda containers handle requests and short jobs, Fargate the long job (the 7.9 GB scan). **Auto scaling is built in:** Lambda adds instances per request (the load test shows it, 4 parallel → new cold starts), and Fargate tasks are one-shot.
- **Load balancers:** ➖ not needed. Function URLs give HTTPS endpoints that scale without an ALB, and an ALB is always on, which our pay-per-use rule forbids.

### 06 Cloud services II: storage, databases, serverless
| Service in the session | FoodChain AI |
|---|---|
| **S3** (and tiers) | Data lake bucket; `raw/` expires after 90 days (lifecycle rule) |
| **Athena** | SQL over the lake, workgroup with a 1 GB scan cap per query |
| **DynamoDB** | `foodchain-watchlist`, on-demand billing, TTL (#70) |
| **Lambda** (and its limits) | API, web, ingestion, pipeline steps, alerts: 6 container functions. Limits respected: 15 min (the long job moved to Fargate), 10 concurrent (Learner Lab) |
| **Step Functions** | Validated price refresh: ingest → validate → choice → publish, retries, catch → SNS (#62). Ran 20 Nov: 22 s |
| **EventBridge** | Monthly schedules (ingestion, refresh), weekly product refresh, the rule on the state machine's `SUCCEEDED` event that triggers the watchlist check, and **API destinations** that ping the website and API every 5 min to keep the demo warm (opt-in, #108) |
| **SQS** | `foodchain-alerts` queue + **DLQ** after 3 failed receives, alarm on the DLQ (#70) |
| **SNS** | Alert topics: refresh not published, alerts stuck in the DLQ |
| **API Gateway** | ➖ Lambda function URLs instead (HTTPS, no extra service); its auth features would need Cognito (see 04) |
| **RDS** | ➖ no relational database. Parquet + DuckDB/Athena covers analytics, and RDS is always on |

### 10–11 Data processing: pipelines, data lake, governance, ingestion, processing, visualisation
- **Pipeline:** ingestion (World Bank, Eurostat, Open Food Facts, FAOSTAT, climate) → cleaning → features → models → API, the 5 stages of the session.
- **Data lake with zones:** `raw/` → `clean/` → `features/` → `models/` (`data_stack.py`), plus `staging/` for not-yet-validated data and `tables/` for Athena.
- **Catalog:** **Glue Data Catalog** (database `foodchain`, crawler) + **Athena**.
- **Format:** **Apache Parquet** everywhere: columnar, compressed, splittable, as the trade-offs slide recommends. DuckDB reads only the Spain rows and the needed columns of the remote 7.9 GB Parquet.
- **Batch, not streaming:** prices are monthly and products weekly, so Kinesis would cost money for no gain.
- **Processing engine:** DuckDB inside Lambda/Fargate instead of Glue jobs or EMR. The data is ~130 MB clean, so a cluster would be idle overhead. Glue is used for the catalog.
- **Visualisation:** our own web dashboard (Radar, charts) instead of QuickSight, because the users are shoppers and buyers, not analysts.
- **Data veracity:** validation before publish (row counts, latest month, key nulls), and honest baselines for every model.

### 12 Data processing for ML: lifecycle, labelling, MLOps
- **Lifecycle:** each of the 10 components has data → baseline → model → evaluation → deployment through the API (`docs/RESULTS.md`).
- **Labelling:** LLM-assisted labelling (C1 training set, C6 functions), declared as Claude-labelled in RESULTS. This is the session's labelling step without Ground Truth.
- **MLOps:** MLflow tracking, models stored in S3, SageMaker training-job launchers, and refresh pipelines that keep the inputs current.
- **AI services:** ➖ Rekognition, Textract and the like don't fit food-price data.

### 14 Observability
- **Now:** CloudWatch **logs** for every Lambda and the Fargate task (1-week retention); **alarms** on Lambda errors, failed refreshes and the DLQ, with SNS actions; dashboard **`FoodChainAI`** (invocations, errors, p90 duration); `infra/status.sh` (state, image, URL, latest errors).
- **Golden signals / RED** (rate, errors, duration) and **USE (saturation):** the `FoodChainAI` dashboard shows request rate, error %, **p95** duration, throttles, and **account concurrency against the Learner Lab limit of 10** (#94).
- **Logs → metrics:** the agent writes one JSON line per tool call, answer and LLM failure (no user text). **Metric filters** turn them into `AgentToolCalls` (per tool), `AgentAnswers`, `AgentAnswerMs` and `LlmErrors`, with an alarm. There are **4 saved Logs Insights queries**. Verified in the lab on 20 Nov: the metrics appear after one agent question, and the "Agent tool usage" query returns rows.
- **Tracing:** **X-Ray** active tracing is enabled on the API Lambda in code, but **Learner Lab blocks X-Ray**: even the console role gets `AccessDenied` on `xray:GetTraceSummaries`, so no traces can be recorded or read. This is documented as a lab limitation (like Bedrock). Logs Insights over `@duration` / `@initDuration` covers request timing and cold starts instead.
- **Synthetic monitoring (keep-warm):** an opt-in EventBridge rule calls the website (`/en`) and the API (`/health`) every 5 minutes through **API destinations**, so presentation-day visitors never hit a 10–17 s cold start, and each ping doubles as a synthetic availability check (#108; `-c keep_warm=on`, off by default).
- **CloudTrail:** the lab account's trail records management events. We query our own data with **Athena**, the same pattern as the session's CloudTrail + Athena example.

### 15 Infrastructure as code
- **Declarative IaC:** **AWS CDK (Python)** synthesises **CloudFormation**, the AWS-native tool in the session: no state file, rollback, change preview. There are **5 stacks**: Data, App, Pipeline, Alerts and Refresh.
- **Learner Lab adaptation:** `cdk deploy` needs bootstrap roles we can't create, so the templates are synthesised bootstrap-free and deployed with `aws cloudformation deploy` (`infra/deploy.sh`).
- **The session's "storytime" lessons:** no ClickOps, a **second account deployed from the same code** (Bosco's lab, the reproducibility proof), one-command deploy, teardown and status.
- **Terraform:** ➖ we chose CDK because the team writes Python and stays inside AWS. The concepts carry over: resources, outputs, parameters (context), modules (stacks).

### 16 GitOps
- **Now:** a mono-repo (infra + app + models), PR-based workflow with review, squash merges, branch-per-issue, and coordination board #60.
- ✅ **CI with GitHub Actions** (#104, as in Lab 5.3; live and green on `main`): on every PR it runs the Python tests, infra template tests, `cdk synth`, web lint and build, and **Trivy** (IaC misconfigurations, secrets, vulnerable dependencies). Trivy found a critical Next.js vulnerability (reachable on the live site), fixed by upgrading `next` to 16.4.1 (#149); the remaining infra findings are accepted with a reason each in `.trivyignore`.
- **CD:** ➖ automatic deployment from GitHub isn't possible. Learner Lab credentials expire every session and can't be stored as long-lived secrets. Deployment stays a one-command manual step (`infra/deploy.sh`).

### 17 SageMaker
- **Training jobs:** launchers for **C1 linker** (#66) and **C7 Ingredient BERT** (#69) with CPU-only instances, a runtime cap, LabRole and no spot. **C7 was trained on AWS** in Bosco's lab: the first try failed on library versions (fixed in #87), the retry completed in 34 min (top-1 28.2% vs 15.1% for the best baseline).
- **Deployment:** ➖ no SageMaker endpoints. They are always on, which breaks our pay-per-use rule and costs lab credit. Models are served from S3 by the API Lambda.
- **Monitoring:** model quality is checked offline against baselines (`docs/RESULTS.md`).

### 18 Generative AI
- **Foundation model:** an external FM (Groq `gpt-oss-120b`, Gemini fallback), because **Bedrock is not available in Learner Lab**. It sits behind one small interface (`api/agent/llm.py`), and the keys are in Secrets Manager.
- **Agents:** the C10 agent plans and calls **9 tools** (all the models with an endpoint): the Bedrock Agents pattern, written in Python.
- **Grounding instead of RAG:** answers must come from tool results, so numbers can be traced; the UI shows every tool call.
- **Guardrails:** system-prompt rules: no price forecasts, say when a model isn't reliable, the Copilot caveats, refuse off-topic questions, answer in the user's language.
- **Evaluation:** a scripted question set with automatic checks (tools used, content, language), compared with the same LLM without tools. Task success: **97% (29/30)**. Not a held-out score: 24 of the questions were used during development; the 6 new ones all pass.
- **Monitoring:** tool-call, answer-time and LLM-error metrics from the agent's logs, with an alarm (#94, see 14).

### Lab 1 (Learner Lab)
The whole system runs in AWS Academy Learner Lab (`us-east-1`, LabRole, budget panel), deployed into **two accounts** from the same repo.

## Gaps being closed before 24 Nov
| Gap | Session | Owner | Issue |
|---|---|---|---|
| ~~GitHub Actions CI + Trivy SAST~~ ✅ live since #104 (found and fixed a critical Next.js CVE, #149) | 16 | Pol | #90, #104, #149 |
| ~~RED dashboard, metric filters, Logs Insights queries~~ ✅ done (#94); X-Ray blocked by the lab | 14 | Jordi | #91 |
| ~~Fargate refresh on AWS~~ ✅ runs end to end (2 min 46 s); validation blocked an incomplete HF export | 06, 11 | Martí | #88, #93, #107, #109 |
| ~~SageMaker C7 run evidence~~ ✅ done (34 min on AWS) | 17 | Bosco | #87, #95 |
