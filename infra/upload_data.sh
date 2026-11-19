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
aws s3 sync "$MODELS/shock_detector/artifacts" "s3://$BUCKET/models/shock_detector/artifacts"   # C4 risk (GET /risk)
# Athena (Glue crawler) needs one folder per table: tables/<name>/<name>.parquet.
for table in clean/off_spain clean/commodity_prices clean/hicp clean/hicp_eu features/exposure; do
  name=$(basename "$table")
  aws s3 cp "$DATA/$table.parquet" "s3://$BUCKET/tables/$name/$name.parquet" --only-show-errors
done
echo "Done. For Athena: aws glue start-crawler --name foodchain-tables (then query in the 'foodchain' workgroup)."
