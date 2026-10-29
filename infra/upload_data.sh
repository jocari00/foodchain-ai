#!/usr/bin/env bash
# Upload the tables and the trained pass-through model to the data lake bucket.
# Run from the repo root after building them locally (data/*.py, models/passthrough/train.py):
#   bash infra/upload_data.sh
# Reads DATA_DIR / MODELS_DIR like the rest of the project (default ./data and ./models).
set -euo pipefail
cd "$(dirname "$0")/.."   # repo root
DATA=${DATA_DIR:-data}
MODELS=${MODELS_DIR:-models}

BUCKET=$(aws cloudformation describe-stacks --stack-name FoodChainData \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
echo "Uploading to s3://$BUCKET ..."
aws s3 sync "$DATA/clean" "s3://$BUCKET/clean" --exclude "*" --include "*.parquet"
aws s3 sync "$DATA/features" "s3://$BUCKET/features" --exclude "*" --include "*.parquet"
aws s3 sync "$MODELS/passthrough/artifacts" "s3://$BUCKET/models/passthrough/artifacts"
echo "Done."
