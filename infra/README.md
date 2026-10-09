# FoodChain AI — AWS infrastructure (CDK, Python) for AWS Academy Learner Lab

Everything on AWS is defined here. `cdk deploy` builds it, `teardown.sh` removes it (including the data,
which the scripts in `data/` can rebuild). Plan and constraints: `docs/PLAN.md` → "Cloud architecture"
and "Learner Lab constraints".

## Learner Lab rules this code follows
- **No IAM roles or policies are created.** Every service uses the pre-created `LabRole`.
- **No `cdk bootstrap`** (it creates IAM roles): stacks use `BootstraplessSynthesizer`, so they can't use CDK
  assets. Container images are pushed to ECR by script and referenced by URI.
- **No custom resources** (they need their own role) and **no AWS Budgets** (not available).
- Region **us-east-1**.

## What exists so far

| Stack | Resources |
|---|---|
| `FoodChainData` | S3 data lake: private, encrypted, SSL only; `raw/` expires after 90 days; prefixes `raw/ clean/ features/ models/`. Outputs: `BucketName`, `LabRoleArn` |

Next stacks (cloud track in the plan): API and front-end Lambdas, price-ingestion Lambdas, Fargate refresh,
Step Functions, SageMaker training jobs.

## Check it without an AWS account

```bash
pip install -r infra/requirements.txt
cd infra
python -m pytest -q tests      # template checks, including "no IAM / no custom resources / no bootstrap"
npx aws-cdk@2 synth            # writes CloudFormation to infra/cdk.out (gitignored)
```

## Deploy (demo account owner)

1. Learner Lab → **Start Lab** → **AWS Details** → **AWS CLI: Show** → copy the three lines into
   `~/.aws/credentials` under `[default]` (they expire when the session ends; repeat each session).
2. Deploy:

```bash
cd infra
export CDK_DEFAULT_REGION=us-east-1
npx aws-cdk@2 deploy FoodChainData          # no bootstrap needed; prints BucketName and LabRoleArn
```

If `cdk deploy` complains about bootstrapping, deploy the synthesized template directly (same result):

```bash
npx aws-cdk@2 synth
aws cloudformation deploy --stack-name FoodChainData --template-file cdk.out/FoodChainData.template.json
```

3. Point the data scripts at the bucket and upload the tables:

```bash
DATA_DIR=s3://<BucketName> python data/hicp.py
DATA_DIR=s3://<BucketName> python data/commodity_prices.py
aws s3 cp data/clean/ s3://<BucketName>/clean/ --recursive --exclude "*" --include "*.parquet"
```

## Tear down (after a demo, or if credit runs low)

```bash
cd infra && bash teardown.sh      # empties the bucket, then destroys the stack
```

Check the remaining credit in the Learner Lab panel each session: it lags 8–12 h, and running out
disables the account and deletes everything.
