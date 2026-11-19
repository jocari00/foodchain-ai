# FoodChain AI on AWS — Cloud Solutions MVP report

Draft, 19 Nov 2026 (MVP due 20 Nov). Sources: `infra/`, PR #58 (deployment, 29 Oct), PR #59 (ingestion,
Athena, monitoring), PR #62 (Step Functions + SNS) and PR #63 (Fargate). Items marked **TODO** need the demo
account (Juli's Learner Lab, `us-east-1`).

**Status:**
- ✅ **Deployed** since 29 Oct: `FoodChainData` and `FoodChainApp`.
- ⏳ **Built and tested, not deployed yet:** `FoodChainPipeline` (#62) and `FoodChainRefresh` (#63).
- ⚠️ Since 17 Nov both function URLs return HTTP 502 (issue #60).

## Architecture as deployed

```mermaid
flowchart LR
  U["User (browser)"] --> WEB["λ Web<br/>Next.js container<br/>function URL"]
  WEB --> API["λ API<br/>FastAPI container<br/>function URL"]
  API --> S3[("S3 data lake<br/>clean/ · features/ · models/")]
  API --> SM["Secrets Manager<br/>LLM API keys"]
  API -.->|agent calls| LLM["Groq LLM (external)<br/>Gemini as fallback"]
  EB["EventBridge rule<br/>20th of each month"] --> ING["λ Ingest<br/>container"]
  ING --> SRC["World Bank · Eurostat"]
  ING --> S3
  S3 --> GLUE["Glue crawler<br/>→ Data Catalog"] --> ATH["Athena workgroup<br/>1 GB cap per query"]
  CW["CloudWatch<br/>3 error alarms + dashboard"] -.-> WEB
  CW -.-> API
  CW -.-> ING
  ECR["ECR<br/>4 container images"] -.-> WEB
  ECR -.-> API
  ECR -.-> ING
  EB2["EventBridge rule<br/>monthly (off until tested)"] -.-> SF
  subgraph SF["Step Functions: validated price refresh (#62)"]
    direction LR
    I2["λ ingest<br/>→ staging/"] --> V2["λ validate"] --> C2{"valid?"}
    C2 -->|yes| P2["λ publish<br/>→ clean/ + tables/"]
  end
  C2 -->|"no / step error"| SNS["SNS alert topic<br/>(e-mail)"]
  P2 --> S3
  EB3["EventBridge rule<br/>weekly (off until tested)"] -.-> FG["ECS Fargate task (#63)<br/>2 vCPU · 8 GB · public subnet, no NAT"]
  HF["Open Food Facts dump<br/>(Hugging Face, 7.9 GB)"] --> FG
  FG -->|"staging → validate → publish"| S3
```

Solid lines: deployed. Inside the Step Functions box and the Fargate task: built and tested, deploy pending.

Defined as code with AWS CDK (Python) in four stacks: `FoodChainData`, `FoodChainApp`, `FoodChainPipeline` and
`FoodChainRefresh`, deployed as CloudFormation templates. Every service runs as the pre-created `LabRole`.

| Service | What it does | Resource |
|---|---|---|
| AWS Lambda (container images) | Website, API (incl. the AI agent), monthly ingestion | `Web` 1 GB, `Api` 2 GB, `Ingest` 1 GB / 5 min |
| Lambda function URLs | HTTPS endpoints for the website and the API | 2 public URLs |
| Amazon S3 | Data lake: `raw/ clean/ features/ models/ tables/ athena-results/`; private, encrypted, SSL only | 1 bucket |
| Amazon ECR | Stores the three container images | `foodchain-api`, `foodchain-web`, `foodchain-ingest` |
| Amazon EventBridge | Runs the price ingestion on the 20th of each month | rule `MonthlyIngest` |
| AWS Secrets Manager | LLM API keys, never in code or in the Lambda environment | `foodchain/llm-api-keys` |
| AWS Glue + Amazon Athena | SQL over the data lake | database `foodchain`, crawler `foodchain-tables`, workgroup `foodchain` |
| Amazon CloudWatch | Logs, an error alarm per function, dashboard `FoodChainAI` | 3 alarms, 1 dashboard |
| AWS Step Functions ⏳ | Price refresh that publishes only validated data: ingest → validate → publish, 2 retries per step | `foodchain-price-refresh` + 1 Lambda (3 steps) |
| Amazon SNS ⏳ | Alert when a refresh is not published (validation failed or a step crashed); also the failed-run alarm | topic `Alerts` (e-mail subscription optional) |
| Amazon ECS on Fargate ⏳ | Weekly product refresh: reads only the Spain rows of the 7.9 GB Open Food Facts dump (too long for Lambda), then ingredients and exposure; staging → validate → publish | cluster `foodchain`, task `foodchain-off-refresh` |
| Amazon VPC ⏳ | Network for the Fargate task: 2 public subnets, **no NAT gateway**, outbound-only security group | 1 VPC |
| AWS CloudFormation + CDK | Infrastructure as code; deploy and tear down in a few commands | 4 stacks |

⏳ = built and tested (template + code tests, local runs), not deployed yet.

## Learner Lab constraints and what we did

| Constraint | Workaround |
|---|---|
| We cannot create IAM roles; `cdk bootstrap` creates some | Bootstrap-free CDK; every resource uses `LabRole`; EventBridge invokes Lambda through a resource policy |
| `cdk deploy` fails (needs `iam:PassRole` on bootstrap roles; found 29 Oct) | CDK only writes the templates; `aws cloudformation deploy` deploys them |
| No Bedrock | External LLM (Groq, Gemini fallback); keys in Secrets Manager |
| No Amplify or CloudFront | Website as a Lambda container with a function URL (HTTPS included) |
| Lambda filesystem is read-only except `/tmp` | DuckDB S3 extensions installed at image build; caches in `/tmp` |
| Max 10 concurrent Lambda executions (account-wide) | 4 functions; Step Functions runs its steps one at a time; the load test sends at most 4 parallel requests |
| `Vpc.from_lookup` needs credentials and a bootstrap role at synth | The Fargate stack creates its own small VPC with named AZs |
| NAT gateways cost money every hour | Public subnets only; the Fargate task gets a public IP |
| $50 credit, shared with another course; exceeding it deletes the account | Pay-per-use only, nothing always on; `infra/teardown.sh` after the final demo |

## Cost report

| Item | Cost |
|---|---|
| ECR images (API 656 MB, web 427 MB, ingest ~1.1 GB) | ~$0.22 / month |
| Secrets Manager (1 secret) | $0.40 / month |
| CloudWatch alarms (3) | $0.30 / month |
| S3 (~140 MB) | < $0.01 / month |
| Lambda (3 functions) | $0 while idle; demo traffic costs cents |
| Glue crawler | ~$0.07 per run |
| ⏳ Step Functions + pipeline Lambda | ~$0 (about 10 state transitions and 3 short Lambda runs a month) |
| ⏳ CloudWatch alarm for failed refreshes (1) | $0.10 / month |
| ⏳ SNS | $0 (e-mail: first 1,000 free) |
| ⏳ Fargate task (2 vCPU / 8 GB ≈ $0.12/h), weekly | ~$0.05 per run if it takes ~25 min (**TODO:** real duration) → ~$0.20 / month |
| ⏳ ECR image `foodchain-off` (388 MB) | ~$0.04 / month |
| Athena | Test query scanned 130 KB (~$0) |
| **Total while deployed** | **≈ $0.95 / month today; ≈ $1.30 / month with #62 and #63; plus cents per use** |

**TODO (lab panel):** actual credit spent so far vs the $50 available.

## Evidence

| What | Result | When |
|---|---|---|
| API `/health`, `POST /scenario` (cocoa +40%) | OK | 29 Oct |
| Agent through the web chat (search → product → substitutes, answer in Spanish) | OK; cold start ~35 s, then ~4 s per answer | 29 Oct |
| Monthly ingestion Lambda, invoked by hand | OK in 24 s | PR #59 |
| Athena test query (exposed products per commodity) | OK, 130 KB scanned | PR #59 |
| Automated tests (app + infrastructure templates) | 122 + 14 passed | PR #59 |
| Function URLs | ⚠️ HTTP 502 | 17–19 Nov (#60) |
| Step Functions steps, real run locally (real World Bank + Eurostat downloads) | 1st run **blocked** by validation (792 legitimately empty pre-1971 EUR prices → rule fixed); 2nd run published Oct 2026 prices | 17 Nov (#62) |
| Fargate image: build + run on a 200k-row slice of the real dump; remote dump readable from the image (read-only filesystem) | OK: 388 MB image; 5 tables written; 4.79 M products' metadata read in 13 s | 18 Nov (#63) |
| Automated tests with #62 | 147 + 19 passed | 17 Nov |

**TODO once the demo is back up:**
- [ ] Load test: `python infra/load_test.py <ApiUrl> <WebUrl>`. It prints the table to paste here: first request (cold) vs warm p50 / p90 / max, and errors; at most 4 parallel requests (Lambda limit).
- [ ] Dashboard screenshot.
- [ ] One Step Functions run and one Fargate run on AWS: duration, peak memory, and a screenshot of the run graph.

## Proposal vs delivered

| In our proposal (14 Oct) | Delivered | Note |
|---|---|---|
| Lambda (API, website, workers) | ✅ | Container images |
| S3 data lake | ✅ | |
| EventBridge scheduled ingestion | ✅ | Monthly prices |
| CloudWatch logs, alarms, dashboard | ✅ | No e-mail yet |
| Athena + Glue | ✅ | |
| Secrets Manager | ✅ | |
| Infrastructure as code | ✅ | CDK synth + CloudFormation |
| SNS e-mail alerts | ⏳ #62 | Topic + alarm action built; the e-mail subscription must be confirmed by hand |
| Step Functions publish workflow (validate → publish, keep last good version) | ⏳ #62 | Deploy pending |
| SQS + dead-letter queue | ⏳ #70 | Alert queue, DLQ after 3 tries + alarm; deploy pending |
| DynamoDB (watchlists, published version) | ⏳ #70 | Watchlist table (on-demand, TTL); deploy pending |
| API Gateway + Cognito | ❌ | Function URLs instead; Cognito is not in our lab's service list |
| ECS Fargate weekly product refresh | ⏳ #63 | Deploy pending; also validates before publishing |
| SageMaker training jobs | ❌ | Models trained locally (small, CPU) |

## Challenges and limitations
- **Learner Lab blocked the standard tools:** `cdk deploy` and IAM role creation; solved by deploying the
  synthesized templates directly and using `LabRole` everywhere.
- **No managed LLM:** the agent depends on an external free tier (rate limits, availability outside AWS).
- **Cold starts:** ~35 s for the first request after idle, because the API loads its tables into memory.
- **Session credentials expire** with each lab session, so deployments are done by hand from a laptop (no CI).
- **One person's account holds the demo:** if that lab is stopped or its credit runs out, the demo is gone.
- **Dependencies moved under us:** DuckDB 2.0 broke our queries (pinned below 2.0), and the World Bank started
  blocking Python's default User-Agent (fixed with an explicit header).
- **Partial data is worse than old data:** both refresh pipelines write to `staging/` first and publish only
  after checks. A real run proved this matters: the checks caught a rule mismatch before anything went live.
- **Scope:** 7 of the 14 proposed items are deployed, and 3 more (Step Functions, SNS, Fargate) are built and
  tested but not deployed. DynamoDB and SQS + dead-letter queue are built and tested in #70 (watchlist alerts).
  Not done: API Gateway + Cognito, SageMaker.
- **No authentication on the API:** the function URLs are public, so anyone with the API URL can list or delete
  any subscriber's watchlist entries by e-mail (`/watchlist`). Acceptable for a demo with fake addresses, but not
  for real users. Outside the lab we would put API Gateway with a Cognito authorizer in front of the API (each user
  only sees their own watches), or at least send a signed unsubscribe link instead of a public DELETE. Cognito
  is not in our lab's service list.
- **Team coordination with several AI agents:** every teammate's Claude Code posts claims on one GitHub issue
  (#60) before touching files, so two agents never edit the same file at once.
