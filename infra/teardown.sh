#!/usr/bin/env bash
# Remove everything FoodChain AI created in the lab account.
# CloudFormation can only delete an empty bucket, so empty it first (data is reproducible from data/*.py).
# Run from infra/ with fresh Learner Lab credentials:  bash teardown.sh
set -euo pipefail

BUCKET=$(aws cloudformation describe-stacks --stack-name FoodChainData \
  --query "Stacks[0].Outputs[?OutputKey=='BucketName'].OutputValue" --output text)
echo "Emptying s3://$BUCKET ..."
aws s3 rm "s3://$BUCKET" --recursive
npx aws-cdk@2 destroy --force
