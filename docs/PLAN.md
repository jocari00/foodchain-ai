# FoodChain AI — Project Plan

One codebase, **graded in two courses**:
- **AI course:** the 10 AI components, each with a metric + baseline.
- **Cloud Solutions course:** the AWS architecture that ingests, trains, scores and serves them. **Front end and backend both run on AWS.** Environment: **AWS Academy Learner Lab** (see constraints below). **Cloud MVP + demo due 20 Nov 2026 (Week 7).**

The cloud work is not a later phase: it runs **in parallel from Week 2** (see "Cloud track").

## Goal

- **AI:** ship **all 10 AI components**, each with a **metric + baseline**, on top of a **core loop that always works**.
- **Cloud:** the core loop runs **on AWS**, serverless and pay-per-use: scheduled ingestion → training on SageMaker → batch scoring pipeline → API + front end on Lambda → LLM agent, defined as code and torn down after demos.

Budget: 6 people × 2 h/week × 7 weeks = **~84 person-hours** (12 team-hours/week). That is tight for 10 models, so the rules below are not optional.

## Rules

1. **v0 before v1.** Every model first ships a minimal version (≤4 person-hours) with a baseline + metric. Only then improve it.
2. **Tier 1 must work end to end by Week 4.** Tiers 2–3 never block it.
3. **Claude Code writes the boilerplate.** Humans spend their time on decisions, data and evaluation.
4. **Cut depth, not breadth.** A model that runs late stays at v0; it is not dropped.
5. **Code freeze end of Week 6.**
6. **Cloud in parallel, not after.** A pipeline step that works locally gets its AWS version the same or the next week.
7. **Nothing always on.** Only pay-per-use services (Lambda, Step Functions, Fargate tasks, SageMaker training jobs, Athena, S3). No EC2, RDS, NAT gateways or always-on endpoints.
8. **Respect Learner Lab limits.** Exceeding a service limit can deactivate the account and delete everything: stay within the limits below.

## Product

- **FoodChain Radar:** "cocoa +40%" → exposed products → estimated shelf-price impact → early warning from climate signals in producing regions.
- **Reformulation Copilot:** suggests reformulations that keep ingredient function and flavor, improve Nutri-Score, and cut cost and commodity risk.
- **Substitute finder (consumer side):** on each product, "less-exposed alternatives": same category, similar nutrition, lower commodity exposure.
- **LLM agent:** calls all models as tools and explains the results.

**Commodities in scope (Week 1 gate):** cocoa (lead demo), coffee, sugar, wheat, sunflower oil, all five, defined in `data/taxonomy/commodities.yaml`. Coverage and price-index quality per commodity in `docs/DATA_REPORT.md`; sunflower oil uses a derived retail index (approximate).
**Market:** products sold in Spain (Open Food Facts, filtered by country).

## Components

Tier 1 = core loop (must always work). Tier 2 = Copilot and substitute finder. Tier 3 = research depth.

| # | Component | Tier | v0 + metric | Owner |
|---|---|---|---|---|
| 1 | Ingredient → commodity linker | T1 | LLM labels 3–5k ingredients → fine-tuned multilingual sentence-transformer. F1 vs keyword baseline | Models |
| 2 | Ingredient % estimator | T1 | Regressor trained on products with declared %. MAE vs OFF estimate | Models |
| 5 | Price pass-through | T1 | Lagged regression World Bank prices → Eurostat HICP. MAE vs naive; 2024 cocoa backtest | Models |
| 10 | LLM agent | T1 | Tools: search / exposure / scenario. Task success on 20 scripted questions | Coders |
| 6 | Ingredient function classifier | T2 | Multi-label (sweetener, emulsifier, fat, thickener…). Macro F1 | Data |
| 8 | Flavor embeddings | T2 | Flavor-compound vectors (FlavorDB / FooDB). Known substitutes rank close | Data |
| 9 | Reformulation optimizer | T2 | Genetic algorithm over ingredient %: max Nutri-Score + flavor similarity, min cost + exposure, keep functions. % of outputs passing constraints vs random search | Coders |
| 7 | Ingredient BERT | T3 | Small MLM trained from scratch on OFF ingredient lists. Masked-token accuracy vs frequency baseline; later a plausibility score for C9 | Models |
| 3 | Knowledge graph + GNN | T3 | Link prediction for missing ingredient → commodity links. AUC vs embedding-similarity baseline | Models |
| 4 | Supply-shock detector | T3 | Climate anomalies in producing regions → bad-harvest probability (FAOSTAT). AUC vs climatology baseline; cocoa (Côte d'Ivoire, Ghana) first | Data |
| S | Substitute finder | T2 | Same category, similar nutrition, lower exposure: product embeddings (nutrition + ingredients) + ranking. Precision@5 on a small hand-checked set vs "same category, random" and "same category, closest nutrition" baselines | Coders + Data |

## Team

| Pair | People | Owns |
|---|---|---|
| **Coders** | Juli, Jordi | Repo, API, front end, C10 agent, C9 optimizer, **cloud track** (infra as code, Lambda API + front end, Step Functions, monitoring) |
| **Data** | Bosco, Martí | Ingestion, exposure table, C6 function classifier, C8 flavor embeddings, C4 shock detector, **porting their ingestion to Lambda / Fargate** |
| **Models** | Roger, Pol | C1 linker, C2 % estimator, C5 pass-through, C7 Ingredient BERT, C3 GNN, evaluation |

## Tech stack (free)

| Layer | Choice |
|---|---|
| Data | Python, DuckDB, Parquet |
| Training | **SageMaker training jobs (CPU: ml.m5 / ml.c5)**, Hugging Face `transformers` + `sentence-transformers`. Kaggle/Colab only for quick experiments, never for final models |
| Classic ML | LightGBM, scikit-learn |
| Graph | PyTorch Geometric |
| Optimization | DEAP or a custom GA, Optuna |
| Experiments | MLflow, file store synced to S3 (no always-on tracking server) |
| Backend | FastAPI (Docker) → AWS Lambda container image + function URL |
| Front end | Next.js (standalone build) → **AWS Lambda container image + function URL** (Amplify and CloudFront are not available in Learner Lab) |
| LLM | **Gemini or Groq free tier**, called from Lambda; API key in **AWS Secrets Manager**. (Bedrock is not available in Learner Lab.) |
| Cloud | S3, Glue Data Catalog + Athena, Lambda, ECR, EventBridge, ECS Fargate (scheduled task), Step Functions, SageMaker (training jobs), Secrets Manager, CloudWatch + SNS. All with the pre-created **`LabRole`** |
| Infrastructure as code | AWS CDK (Python), **bootstrap-free** (`cdk bootstrap` creates IAM roles, which Learner Lab forbids); fallback: plain CloudFormation |
| Collaboration | GitHub (Issues + Project board), Claude Code with shared `.claude/` plugins and skills |

**Portability rule:** every storage path is a config value (`./data` locally → `s3://bucket` on AWS). Ingestion, training, API and front end stay separate components.

## Data sources

| Source | Use |
|---|---|
| Open Food Facts (Parquet/CSV dump) | Products, ingredients, percentage estimates, nutrition, categories |
| World Bank Commodity Prices ("Pink Sheet"), monthly | Cocoa, coffee, sugar, wheat, oils |
| Eurostat HICP (ECOICOP sub-indices), monthly | Retail price indices per food category (Spain / EU) |
| FAOSTAT | Producing countries, yearly production and yields per commodity: the **target** of C4 (bad harvest?) |
| Climate data: **ERA5** reanalysis (Copernicus; also on the Registry of Open Data on AWS), **CHIRPS** rainfall | Temperature / precipitation anomalies in producing regions (C4 features) |
| **NOAA Oceanic Niño Index (ONI)** | El Niño / La Niña, monthly (C4 feature; El Niño drove the 2023–24 cocoa crisis) |
| **EM-DAT** (CRED, free academic registration) | Historical natural disasters (droughts, floods, storms) by country and date (C4 features / labels) |
| **GDACS**, **NASA EONET** | Live disaster alerts and natural events (the "live radar"; polled by a scheduled Lambda) |
| FlavorDB / FooDB | Flavor compounds per ingredient (C8) |
| Nutri-Score public specification | Scoring function for the optimizer (C9) |

## Sprint plan (7 weeks)

Each person takes **one GitHub Issue per week, sized to ~2 h** with Claude Code. Weekly 15-min sync. Done = merged to `main` (+ a metric, for model tasks).

### Week 1 — Setup + data reality check
- **Coders:** repo skeleton (`/data`, `/models`, `/api`, `/web`), `CLAUDE.md`, shared plugins, FastAPI + Next.js hello world deployed.
- **Data:** download OFF, filter Spain → Parquet. Report: # products, # with ingredient percentages, # containing cocoa/coffee/sugar/wheat/sunflower oil.
- **Models:** define commodity taxonomy; hand-label 300 ingredients (test set); confirm the Eurostat chocolate index and World Bank cocoa series exist and overlap in time.
- 🚦 **Gate:** choose commodities in scope based on coverage.
- ☁️ **Cloud:** none (data reality check first).

### Week 2 — Building blocks
- C1 linker v0 (baseline: keyword matching; report F1).
- Ingest World Bank prices + Eurostat HICP → Parquet.
- Start labels for C6 function classifier.
- Agent skeleton (C10).
- ☁️ **Cloud:** pick the **demo account** (one teammate's Learner Lab, `us-east-1`); note the credit amount; CDK app (bootstrap-free, `LabRole`) with the S3 bucket `raw/ clean/ features/ models/`; `DATA_DIR=s3://…` works for the data scripts (DuckDB `httpfs`); upload the clean Parquet files; LLM API key in Secrets Manager.

### Week 3 — Exposure
- Exposure table (product → ingredient → commodity).
- FAOSTAT + climate data ingestion.
- C2 % estimator v0, C5 pass-through v0.
- ☁️ **Cloud:** price ingestion (`hicp.py`, `commodity_prices.py`) as **Lambda functions on an EventBridge schedule** (monthly); FastAPI **and the Next.js front end** as **Lambda container images + function URLs**; Glue Data Catalog + Athena tables over S3.

### Week 4 — 🎯 Core loop live
- Core loop live on cocoa (Tier 1 end to end).
- C6 v0, flavor data ingestion, 2024 cocoa backtest + demo chart.
- Start C7 Ingredient BERT training as a **SageMaker training job** (CPU, so keep the model small).
- ☁️ **Cloud:** Open Food Facts refresh as a **scheduled Fargate task** (DuckDB reads only the Spain rows/columns from the remote Parquet; too big for Lambda); first **SageMaker training job** (linker C1 on CPU) writing the model to S3.
- 🚦 **Milestone:** Tier 1 works end to end, **locally and on AWS**. Internal demo.

### Week 5 — Copilot
- C9 optimizer v0 + Copilot UI.
- C8 flavor embeddings v0, C4 shock detector v0.
- Substitute finder v0 on the product page (+ agent tool).
- C7 evaluation; build the graph for C3.
- ☁️ **Cloud:** **Step Functions batch scoring pipeline**: ingest → ingredients → linker inference → exposure → price impact → results in S3/Athena (the "live radar"), steps run **one at a time** (10-concurrent-Lambda limit); agent Lambda calls the external LLM; climate/disaster ingestion for C4.

### Week 6 — Integration + freeze
- All models exposed as agent tools.
- C9 uses C7 (plausibility) + C8 (flavor similarity).
- C3 GNN v0.
- Final `docs/RESULTS.md` (every model: metric + baseline).
- ☁️ **Cloud:** CloudWatch logs, alarms and a dashboard; cost report (lab budget spent vs credit); one-command deploy and teardown (`cdk deploy` / `cdk destroy`); a fresh deploy into a second teammate's lab to prove it is reproducible.
- 🚦 **Code freeze end of Week 6.**

### Week 7 — Demo
- Everyone: demo script, slides (problem → live demo → models & metrics → business case → vision), rehearsal ×2. **No new features.**
- ☁️ **Cloud deliverables (20 Nov):** live demo on AWS, architecture diagram, cost report, and a report on challenges and limitations.

## Risks

| Risk | Mitigation |
|---|---|
| 84 hours for 10 models | v0-first rule; cut depth, not breadth; Claude Code for boilerplate |
| Few products have ingredient percentages | Use OFF estimates as baseline; C2 trained on products with declared % |
| Price data too coarse (category, not product level) | Present it honestly: category pass-through × product exposure |
| Pass-through model is weak (~141 monthly points per commodity, many confounders: energy, wages, other ingredients) | Lagged elasticity regression as the main model, food-total index as control; report the weakness honestly |
| Climate / yield join is hard | Cocoa only first (Côte d'Ivoire, Ghana) |
| Flavor data sparse | Fall back to LLM-generated flavor descriptors |
| Integration chaos | Every model is an API endpoint from its v0 |
| LLM API cost | Free tier in dev, cache agent responses, cap calls |
| Cloud becomes an afterthought | Cloud track every week from Week 2; Tier 1 milestone requires AWS too |
| No Bedrock in Learner Lab | External free-tier LLM behind one small interface, key in Secrets Manager; documented as a limitation |
| `cdk bootstrap` fails (cannot create IAM roles) | Bootstrap-free CDK synthesizer, images pushed to ECR by script, `LabRole` everywhere; fallback: deploy the synthesized CloudFormation template directly |
| Lambda limit: 10 concurrent executions for the whole account | Pipeline steps run sequentially (no parallel fan-out); light front end; checked before the demo |
| Exceeding a Learner Lab limit deactivates the account | Only listed services and instance types; no EC2; everything as code so it can be redeployed |
| SageMaker is CPU-only | Small models (MiniLM linker, tiny Ingredient BERT); spot-free short jobs |
| Lab credentials expire every session (~4 h) | Deploy from a laptop with fresh credentials from "AWS Details" (no CI deploys) |
| Lambda package limits (250 MB zip) | Container images (up to 10 GB) for anything with ML libraries; keep models small |
| OFF dump too big for Lambda (7.9 GB, 15 min limit) | Scheduled Fargate task reading only needed rows/columns remotely |
| Running out of lab credit (account disabled, everything lost) | Pay-per-use only; check the lab budget each session (it lags 8–12 h); `cdk destroy` after demos; infra and data reproducible from the repo |

## Cloud architecture (AWS)

| Layer | Local | AWS |
|---|---|---|
| Storage | Parquet in `./data` (raw / clean / features) | **S3** data lake, same layout |
| Query | DuckDB | DuckDB on S3 (scripts, Lambda) + **Glue Data Catalog / Athena** (SQL, dashboards) |
| Small ingestion (World Bank, Eurostat) | `python data/*.py` | **Lambda** (container) on **EventBridge Scheduler**, monthly |
| Product refresh (Open Food Facts) | `python data/off_spain.py` | **ECS Fargate** scheduled task, weekly |
| Scoring pipeline | Scripts in sequence | **Step Functions**: ingest → ingredients → linker → exposure → price impact |
| Models | Trained locally / Kaggle (experiments) | **SageMaker training jobs** (CPU) → model files in S3 → inference in Lambda / pipeline |
| API | FastAPI in Docker | Same image on **Lambda + function URL** (AWS Lambda Web Adapter) |
| Agent LLM | Gemini/Groq free tier | Same external LLM, called from the agent **Lambda**; key in **Secrets Manager** (no Bedrock in Learner Lab) |
| Front end | `npm run dev` | Next.js standalone build in a **Lambda container + function URL** (AWS Lambda Web Adapter) |
| Ops & security | — | **`LabRole`** for every service (no custom roles in Learner Lab), **CloudWatch** logs/alarms/dashboard, **SNS** email alerts, **Secrets Manager** |
| Infrastructure | — | **AWS CDK (Python), bootstrap-free**: `cdk deploy` / `cdk destroy` |

**Budget:** Learner Lab credit is a hard cap (AWS Budgets itself is not available to us): pay-per-use only, short CPU training jobs, check the lab budget every session, tear down after demos.

### Learner Lab constraints (from the lab README, 2025-06-24)

| Constraint | What we do |
|---|---|
| Regions `us-east-1` / `us-west-2` only | Everything in **us-east-1** |
| No IAM users/roles; pre-created **`LabRole`** | Every Lambda, Fargate task, Step Functions state machine, SageMaker job and EventBridge rule uses `LabRole` |
| ECR: console user can push, `LabRole` read-only | Push images from a laptop / CloudShell; Lambdas pull them |
| Lambda: **max 10 concurrent executions** (account-wide) | Sequential pipeline; small number of functions |
| SageMaker: ml.t3 / m5 / c5 only (no GPU); max 2 notebooks / 2 apps | CPU training jobs; small models |
| Not available: **Bedrock, Amplify, CloudFront, AWS Budgets** | External LLM; front end on Lambda; function URLs (HTTPS) instead of CloudFront; lab budget panel |
| One account per student; resources persist between sessions; credentials expire per session | One **demo account**; anyone can deploy a copy into their own lab from `infra/` |
| Exceeding a limit may deactivate the account and delete everything | Stay inside the table above; everything reproducible from the repo |

