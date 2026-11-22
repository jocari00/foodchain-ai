# FoodChain AI — AWS infrastructure (CDK, Python) for AWS Academy Learner Lab

Everything on AWS is defined here: `cdk deploy` builds it, `teardown.sh` removes it (including the data, which
the scripts in `data/` can rebuild). Plan and constraints: `docs/PLAN.md` → "Cloud architecture" and
"Learner Lab constraints".

## Learner Lab rules this code follows
- **No IAM roles or policies are created.** Every service uses the pre-created `LabRole`.
- **No `cdk bootstrap`** (it creates IAM roles): stacks use `BootstraplessSynthesizer`, so they can't use CDK
  assets. Container images are built and pushed to ECR by `push_images.sh` and referenced by tag.
- **No custom resources** (they need their own role) and **no AWS Budgets** (not available). Region **us-east-1**.

## Stacks

| Stack | Resources |
|---|---|
| `FoodChainData` | S3 data lake: private, encrypted, SSL only; `raw/` expires after 90 days; prefixes `raw/ clean/ features/ models/`. Outputs `BucketName`, `LabRoleArn` |
| `FoodChainApp` | **API** (`api/Dockerfile`, 2 GB) and **web front end** (`web/Dockerfile`, 1 GB) as Lambda container images, each with a public **function URL**. Outputs `ApiUrl`, `WebUrl` |
| `FoodChainPipeline` | **Validated price refresh**: Step Functions workflow ingest → validate → publish (only valid data replaces the live tables), 2 retries per step, **SNS alert** + CloudWatch alarm when a run is not published. Monthly schedule created **disabled** until tested. Outputs `StateMachineArn`, `AlertTopicArn` |
| `FoodChainAlerts` | **Watchlist alerts**: DynamoDB table `foodchain-watchlist` (on-demand, TTL), SQS queue `foodchain-alerts` with a **dead-letter queue** (3 tries, kept 14 days, alarm), two Lambdas (`data/alerts_lambda.py`, `foodchain-ingest` image) run after each published price refresh, SNS e-mail topic. Outputs `WatchlistTable`, `AlertsQueueUrl`, `AlertTopicArn` |

## Check it without an AWS account

```bash
pip install -r infra/requirements.txt
cd infra
python -m pytest -q tests      # template checks, incl. "no IAM / no custom resources / no bootstrap"
npx aws-cdk@2 synth            # CloudFormation in infra/cdk.out (gitignored)
```

Run the containers locally exactly as on Lambda (read-only filesystem, only `/tmp` writable):

```bash
docker build -f api/Dockerfile -t foodchain-api . && docker build -t foodchain-web web
docker network create fcnet
docker run -d --name fc-api --network fcnet --read-only --tmpfs /tmp -v "$PWD/data:/data:ro" \
  -v "$PWD/models:/models:ro" -e DATA_DIR=/data -e MODELS_DIR=/models foodchain-api
docker run -d --name fc-web --network fcnet --read-only --tmpfs /tmp -p 8080:8080 -e API_URL=http://fc-api:8080/ foodchain-web
# open http://localhost:8080
```

## One command

```bash
bash infra/deploy.sh                 # fresh lab credentials in ~/.aws/credentials; data built locally (step 0 below)
bash infra/deploy.sh --tag <tag>     # images already pushed: skip the Docker builds
bash infra/status.sh                 # read-only: stacks, Lambda state and why, images in ECR, URLs, latest errors
bash infra/teardown.sh               # remove everything
```
`deploy.sh` does steps 1–4 below in order (synth → `FoodChainData` → upload data → LLM secret → push images →
`FoodChainApp`, then `FoodChainPipeline` / `FoodChainRefresh` if they exist), prints the URLs and checks that the
API answers. It's safe to re-run. Options: `ALERT_EMAIL=you@example.com`, `SKIP_DATA=1`, `SKIP_SECRET=1`.
Works in any teammate's Learner Lab, so a second copy of the demo is one command away.

## Deploy (demo account owner; ~15 min the first time)

0. Build the data and the model locally (`python data/off_spain.py`, `ingredients.py`, `exposure.py`,
   `hicp.py`, `commodity_prices.py`, `python models/passthrough/train.py`).
1. Learner Lab → **Start Lab** → **AWS Details** → **AWS CLI: Show** → copy into `~/.aws/credentials`
   (`[default]`). They expire when the session ends.
2. Data lake, then the data. `cdk deploy` does **not** work in Learner Lab (tested 29 Oct: it needs
   `iam:PassRole` on the bootstrap roles), so CDK only writes the templates and CloudFormation deploys them:
   ```bash
   cd infra && CDK_DEFAULT_REGION=us-east-1 npx aws-cdk@2 synth -c image_tag=<tag> >/dev/null
   aws cloudformation deploy --stack-name FoodChainData --template-file cdk.out/FoodChainData.template.json && cd ..
   DATA_DIR=C:/fc-data bash infra/upload_data.sh     # DATA_DIR / MODELS_DIR as in .env
   python infra/put_llm_secret.py                     # LLM keys from .env → Secrets Manager, never printed
   ```
3. Images, then the app (the push script prints the image tag, the current commit):
   ```bash
   bash infra/push_images.sh
   cd infra && CDK_DEFAULT_REGION=us-east-1 npx aws-cdk@2 synth -c image_tag=<tag> >/dev/null
   aws cloudformation deploy --stack-name FoodChainApp --template-file cdk.out/FoodChainApp.template.json
   ```
4. Open the `WebUrl` output. The first request after idle is slow (cold start: the API loads its tables).

Redeploy after code changes: repeat step 3 (new commit → new tag). After data changes: repeat `upload_data.sh`.

## Validated price refresh (Step Functions)

Ingest writes to `staging/<run>/`, validate compares it with the live `clean/` tables (not empty, key columns
present and complete, not > 10% fewer rows, latest month not older), and only then publish copies it to `clean/`
and `tables/`. A failed step or failed check sends an SNS alert and leaves the website on the last good data.
The steps are `data/pipeline_lambda.py`, in the `foodchain-ingest` image (no extra image to push).

```bash
# after step 3 above (same tag); add -c alert_email=you@example.com for e-mail alerts (confirm the e-mail AWS sends)
cd infra && CDK_DEFAULT_REGION=us-east-1 npx aws-cdk@2 synth -c image_tag=<tag> >/dev/null
aws cloudformation deploy --stack-name FoodChainPipeline --template-file cdk.out/FoodChainPipeline.template.json
aws stepfunctions start-execution --state-machine-arn <StateMachineArn output>   # then watch it in the console
```
Locally, the same three steps: `python data/pipeline_lambda.py`. Once it has run fine on AWS, switch the monthly
schedule over: synth with `-c pipeline_schedule=on` and remove `MonthlyIngest` from `FoodChainApp`.

## Watchlist alerts (DynamoDB + SQS)

Users watch a commodity with a threshold (`POST /watchlist`, e.g. cocoa +10% month on month). Each time the price
refresh (`FoodChainPipeline`) succeeds, an EventBridge rule runs `check_watchlists`, which queues one SQS message per
crossed threshold; `send_alerts` publishes them to the SNS topic. A message that fails 3 times lands in the DLQ and
raises an alarm. Same image as the ingest Lambda, so no extra image to push.

```bash
# after FoodChainPipeline; add -c alerts_email=you@example.com for e-mail alerts (confirm the e-mail AWS sends)
cd infra && CDK_DEFAULT_REGION=us-east-1 npx aws-cdk@2 synth -c image_tag=<tag> >/dev/null
aws cloudformation deploy --stack-name FoodChainAlerts --template-file cdk.out/FoodChainAlerts.template.json
aws lambda invoke --function-name <CheckWatchlistsFunction output> out.json && cat out.json   # a check by hand
```
The API needs `WATCHLIST_TABLE=foodchain-watchlist` in its environment for `/watchlist` (503 without it).

## Watchlist login (Cognito)

`FoodChainApp` creates a Cognito user pool, a hosted login page and a PKCE app client; their ids go to the secret
`foodchain/auth-config`, which the API reads at runtime (#100).
- **Tear down with `infra/teardown.sh`, not `cdk destroy`:** CloudFormation only *schedules* the secret's deletion
  (30 days), which blocks a redeploy with the same name. The script force-deletes it. After a manual destroy:
  `aws secretsmanager delete-secret --secret-id foodchain/auth-config --force-delete-without-recovery`.
- **Before a demo, create the account in advance:** Cognito's default e-mail sender allows ~50 e-mails a day, and
  the verification code can land in spam.
- The ID token lasts 1 hour, with no refresh: after that the site asks you to log in again.

## Demo day: keep it warm (#108)

Cold starts take 10–17 s per page (the API loads its tables into memory). Before a presentation, turn on the
keep-warm pings (an EventBridge rule every 5 min calling the web `/en` and the API `/health` through API
destinations; no extra Lambda, LabRole, about a cent a day), and **turn them off afterwards**:

With the deploy script: `KEEP_WARM=on bash infra/deploy.sh` (every deploy until the presentation needs it, or the
rule goes back to disabled; QA-52). By hand:

```bash
cd infra && CDK_DEFAULT_REGION=us-east-1 npx aws-cdk@2 synth -c image_tag=<tag> -c keep_warm=on >/dev/null
aws cloudformation deploy --stack-name FoodChainApp --template-file cdk.out/FoodChainApp.template.json
# after the presentation: the same without -c keep_warm=on (the rule goes back to DISABLED)
```

## Tear down (after a demo, or if credit runs low)

```bash
bash infra/teardown.sh      # empties the bucket, destroys both stacks, deletes the ECR repositories
```

Check the remaining credit in the Learner Lab panel each session: it lags 8–12 h, and running out disables the
account and deletes everything. Lambda is limited to **10 concurrent executions** for the whole account.
