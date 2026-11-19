#!/usr/bin/env bash
# What is deployed and is it healthy? Read-only: changes nothing. Run with fresh lab credentials:
#   bash infra/status.sh
# For each stack: its status. For each Lambda: state (Active / Inactive / Failed) and why, whether its image is
# still in ECR, whether its URL answers, and its latest errors in CloudWatch Logs (last 24 h).
set -uo pipefail
REGION=${AWS_REGION:-us-east-1}
export AWS_DEFAULT_REGION=$REGION

if ! aws sts get-caller-identity >/dev/null 2>&1; then
  echo "No valid AWS credentials (Learner Lab → AWS Details → AWS CLI)."; exit 1
fi

echo "=== Stacks"
for stack in FoodChainData FoodChainApp FoodChainPipeline FoodChainRefresh; do
  status=$(aws cloudformation describe-stacks --stack-name "$stack" --query "Stacks[0].StackStatus" --output text 2>/dev/null)
  echo "$stack: ${status:-not deployed}"
done

echo
echo "=== Lambda functions"
since=$(( ($(date +%s) - 86400) * 1000 ))
for stack in FoodChainApp FoodChainPipeline; do
  functions=$(aws cloudformation describe-stack-resources --stack-name "$stack" \
    --query "StackResources[?ResourceType=='AWS::Lambda::Function'].PhysicalResourceId" --output text 2>/dev/null)
  for fn in $functions; do
    read -r state reason update image < <(aws lambda get-function --function-name "$fn" \
      --query "[Configuration.State, Configuration.StateReasonCode, Configuration.LastUpdateStatus, Code.ImageUri]" \
      --output text 2>/dev/null)
    echo "--- $fn"
    echo "    state: $state (reason: $reason, last update: $update)"
    repo_tag=${image##*/}                 # foodchain-api:abc123
    if aws ecr describe-images --repository-name "${repo_tag%%:*}" --image-ids imageTag="${repo_tag##*:}" >/dev/null 2>&1; then
      echo "    image: $repo_tag in ECR"
    else
      echo "    image: $repo_tag MISSING from ECR → bash infra/push_images.sh ${repo_tag##*:}, then redeploy"
    fi
    url=$(aws lambda get-function-url-config --function-name "$fn" --query FunctionUrl --output text 2>/dev/null)
    if [ -n "$url" ]; then
      path=$([ "${repo_tag%%:*}" = foodchain-api ] && echo health || echo "")
      echo "    url: $url → HTTP $(curl -s -m 90 -o /dev/null -w '%{http_code}' "${url%/}/$path")"
    fi
    case "$state" in
      Inactive) echo "    → Inactive (unused for weeks). The next call reactivates it in a few minutes; if it stays" \
                     "Inactive/Failed, redeploy: bash infra/deploy.sh --tag ${repo_tag##*:}" ;;
      Failed)   echo "    → Failed: see the reason above (often the image is missing or LabRole cannot pull it)" ;;
    esac
    errors=$(aws logs filter-log-events --log-group-name "/aws/lambda/$fn" --start-time "$since" \
      --filter-pattern '?ERROR ?Error ?Traceback ?"Task timed out" ?exited' --max-items 5 \
      --query "events[].message" --output text 2>/dev/null | tr '\t' '\n' | cut -c1-200)
    [ -n "$errors" ] && [ "$errors" != None ] && echo "    latest errors (24 h):" && echo "$errors" | sed 's/^/      /'
  done
done

echo
echo "=== Price refresh (Step Functions): latest run"
machine=$(aws cloudformation describe-stacks --stack-name FoodChainPipeline \
  --query "Stacks[0].Outputs[?OutputKey=='StateMachineArn'].OutputValue" --output text 2>/dev/null)
if [ -n "$machine" ] && [ "$machine" != None ]; then
  aws stepfunctions list-executions --state-machine-arn "$machine" --max-items 1 \
    --query "executions[0].[name,status,startDate]" --output text 2>/dev/null || echo "no runs yet"
else
  echo "not deployed"
fi
