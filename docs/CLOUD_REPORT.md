# FoodChain AI on AWS — Cloud Solutions MVP report

Draft, 17 Nov 2026 (MVP due 20 Nov). Sources: `infra/`, PR #58 (deployment, 29 Oct) and PR #59 (ingestion,
Athena, monitoring). Items marked **TODO** need the demo account (Juli's Learner Lab, `us-east-1`).

**Status:** deployed since 29 Oct. ⚠️ On 17 Nov both function URLs return HTTP 502 (being checked, issue #60).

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
  ECR["ECR<br/>3 container images"] -.-> WEB
  ECR -.-> API
  ECR -.-> ING
```

Defined as code with AWS CDK (Python) in two stacks, `FoodChainData` and `FoodChainApp`, deployed as CloudFormation
templates. Every service runs as the pre-created `LabRole`.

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
| AWS CloudFormation + CDK | Infrastructure as code; deploy and tear down in a few commands | 2 stacks |

## Learner Lab constraints and what we did

| Constraint | Workaround |
|---|---|
| We cannot create IAM roles; `cdk bootstrap` creates some | Bootstrap-free CDK; every resource uses `LabRole`; EventBridge invokes Lambda through a resource policy |
| `cdk deploy` fails (needs `iam:PassRole` on bootstrap roles; found 29 Oct) | CDK only writes the templates; `aws cloudformation deploy` deploys them |
| No Bedrock | External LLM (Groq, Gemini fallback); keys in Secrets Manager |
| No Amplify or CloudFront | Website as a Lambda container with a function URL (HTTPS included) |
| Lambda filesystem is read-only except `/tmp` | DuckDB S3 extensions installed at image build; caches in `/tmp` |
| Max 10 concurrent Lambda executions (account-wide) | 3 functions; ingestion runs once a month |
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
| Athena | Test query scanned 130 KB (~$0) |
| **Total while deployed** | **≈ $0.95 / month + cents per use** |

**TODO (lab panel):** actual credit spent so far vs the $50 available.

## Evidence

| What | Result | When |
|---|---|---|
| API `/health`, `POST /scenario` (cocoa +40%) | OK | 29 Oct |
| Agent through the web chat (search → product → substitutes, answer in Spanish) | OK; cold start ~35 s, then ~4 s per answer | 29 Oct |
| Monthly ingestion Lambda, invoked by hand | OK in 24 s | PR #59 |
| Athena test query (exposed products per commodity) | OK, 130 KB scanned | PR #59 |
| Automated tests (app + infrastructure templates) | 122 + 14 passed | PR #59 |
| Function URLs | ⚠️ HTTP 502 | 17 Nov (#60) |

**TODO:** dashboard screenshot; a short load test (latency and errors, cold vs warm) once the demo is back up.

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
| SNS e-mail alerts | ❌ | A subscription must be confirmed by e-mail |
| Step Functions publish workflow (validate → publish, keep last good version) | ❌ | Next step |
| SQS + dead-letter queue | ❌ | |
| DynamoDB (watchlists, published version) | ❌ | |
| API Gateway + Cognito | ❌ | Function URLs instead; Cognito is not in our lab's service list |
| ECS Fargate weekly product refresh | ❌ | Product data is uploaded from a laptop |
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
- **Scope:** about half of the proposed cloud services are in place; the event-driven parts (Step Functions,
  SQS, SNS, DynamoDB) are the gap.
