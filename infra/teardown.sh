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
# CloudFormation, not `cdk destroy`: CDK's deploy roles need iam:PassRole, which Learner Lab denies.
for stack in FoodChainAlerts FoodChainPipeline FoodChainApp FoodChainRefresh FoodChainData; do  # the bucket last: the others use it
  aws cloudformation delete-stack --stack-name "$stack"
  aws cloudformation wait stack-delete-complete --stack-name "$stack" && echo "Deleted stack $stack"
done

for repo in foodchain-api foodchain-web foodchain-ingest foodchain-off; do  # stored images cost a little every month
  aws ecr delete-repository --repository-name "$repo" --force >/dev/null 2>&1 && echo "Deleted ECR $repo" || true
done

# The login settings secret (created by FoodChainApp): CloudFormation only schedules its deletion (30 days), which
# would block a redeploy with the same name, so delete it for good.
aws secretsmanager delete-secret --secret-id foodchain/auth-config --force-delete-without-recovery >/dev/null 2>&1 \
  && echo "Deleted the login settings secret" || true

# The LLM keys ($0.40/month): scheduled for deletion (7-day recovery window); put_llm_secret.py recreates it.
aws secretsmanager delete-secret --secret-id foodchain/llm-api-keys --recovery-window-in-days 7 >/dev/null 2>&1   && echo "Scheduled deletion of the LLM secret" || true
