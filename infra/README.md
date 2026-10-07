# FoodChain AI — AWS infrastructure (CDK, Python)

Everything on AWS is defined here. `cdk deploy` builds it, `cdk destroy` removes it (including the data, which
the scripts in `data/` can rebuild). Plan and architecture: `docs/PLAN.md` → "Cloud architecture".

## What exists so far

| Stack | Resources |
|---|---|
| `FoodChainData` | S3 data lake (private, encrypted, SSL only; `raw/` expires after 90 days), `IngestRole` (write `raw/`, `clean/`), `AppRole` (read `clean/ features/ models/`, write `features/`), monthly budget with email alerts at $10 / $25 / $40 (actual + forecast) |

Later stacks (cloud track in the plan): price-ingestion Lambdas, API Lambda, Fargate refresh, Step Functions.

## Check it without an AWS account

```bash
pip install -r infra/requirements.txt
cd infra
python -m pytest -q tests      # checks on the generated template
npx aws-cdk@2 synth            # writes CloudFormation to infra/cdk.out (gitignored)
```

## Deploy (account owner, after issue #20: budgets + Bedrock + CLI access)

```bash
cd infra
npx aws-cdk@2 bootstrap                                   # once per account/region
npx aws-cdk@2 deploy -c budget_email=you@example.com      # prints BucketName and role ARNs
```

Then point the data scripts at the bucket and upload the tables:

```bash
DATA_DIR=s3://<BucketName> python data/hicp.py
DATA_DIR=s3://<BucketName> python data/commodity_prices.py
aws s3 cp data/clean/ s3://<BucketName>/clean/ --recursive --exclude "*" --include "*.parquet"
```

## Tear down (after a demo)

```bash
npx aws-cdk@2 destroy
```

The budget email is never hardcoded: pass `-c budget_email=...` or set `BUDGET_EMAIL`. Without it, the stack
deploys without budget alerts and `cdk synth` prints a warning.
