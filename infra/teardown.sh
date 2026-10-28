#!/usr/bin/env bash
# Remove everything FoodChain AI created in the lab account: both stacks, the data, the container images.
# CloudFormation can only delete an empty bucket, so empty it first (data is reproducible from data/*.py).
# Run with fresh Learner Lab credentials:  bash infra/teardown.sh
set -euo pipefail
cd "$(dirname "$0")"   # infra/

BUCKET=$(aws cloudformation describe-stacks --stack-name FoodChainData \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
echo "Emptying s3://$BUCKET ..."
aws s3 rm "s3://$BUCKET" --recursive
npx aws-cdk@2 destroy --all --force          # FoodChainApp first (it uses the bucket), then FoodChainData

for repo in foodchain-api foodchain-web; do  # stored images cost a little every month
  aws ecr delete-repository --repository-name "$repo" --force >/dev/null 2>&1 && echo "Deleted ECR $repo" || true
done
