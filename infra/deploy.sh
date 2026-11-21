#!/usr/bin/env bash
# Deploy (or update) all of FoodChain AI in the current Learner Lab account with one command.
#   bash infra/deploy.sh                 build + push the images for the current commit, then deploy everything
#   bash infra/deploy.sh --tag <tag>     reuse images already pushed with that tag (no Docker build)
# Optional: ALERT_EMAIL=you@example.com (SNS e-mails from the price refresh; confirm the e-mail AWS sends),
#           SKIP_DATA=1 (don't upload data/models), SKIP_SECRET=1 (don't store the LLM keys from .env).
# Needs: fresh lab credentials (Learner Lab → AWS Details → AWS CLI → ~/.aws/credentials), Docker, Node (npx),
# Python with infra/requirements.txt, and the data built locally (infra/README.md → Deploy, step 0).
#
# Steps: check credentials → synth all stacks → FoodChainData (bucket) → upload data → LLM secret → push images →
# the other stacks in order → print the URLs → check the API answers. Every step can be re-run: CloudFormation only
# changes what changed, the upload syncs, the secret is updated in place. Undo everything: bash infra/teardown.sh
set -euo pipefail
cd "$(dirname "$0")/.."   # repo root

REGION=${AWS_REGION:-us-east-1}
export AWS_REGION=$REGION AWS_DEFAULT_REGION=$REGION CDK_DEFAULT_REGION=$REGION
TAG="" ; PUSH=1
if [ "${1:-}" = "--tag" ]; then TAG=${2:?usage: deploy.sh --tag <tag>}; PUSH=0; fi
TAG=${TAG:-$(git rev-parse --short HEAD)}
# Deploy order: the bucket first (the others import it), then the app, then the optional pipelines.
STACKS=(FoodChainData FoodChainApp FoodChainPipeline FoodChainAlerts FoodChainRefresh)

step() { echo; echo "=== $*"; }
output() {  # output <stack> <key>
  aws cloudformation describe-stacks --stack-name "$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text 2>/dev/null || true
}

step "1/7 Credentials"
if ! ACCOUNT=$(aws sts get-caller-identity --query Account --output text 2>/dev/null); then
  echo "No valid AWS credentials. Learner Lab → Start Lab → AWS Details → AWS CLI: Show → paste into ~/.aws/credentials"
  exit 1
fi
echo "Account $ACCOUNT, region $REGION, image tag $TAG"

step "2/7 Synthesize the CloudFormation templates (CDK, bootstrap-free)"
[ -d .venv ] && export PATH="$PWD/.venv/bin:$PATH"   # cdk.json runs "python app.py": needs aws-cdk-lib
(cd infra && CDK_DEFAULT_ACCOUNT=$ACCOUNT npx -y aws-cdk@2 synth -q -c image_tag="$TAG" \
  ${ALERT_EMAIL:+-c alert_email="$ALERT_EMAIL"} ${KEEP_WARM:+-c keep_warm="$KEEP_WARM"} >/dev/null)

deploy_stack() {  # `cdk deploy` needs iam:PassRole on the bootstrap roles, which Learner Lab denies
  echo "--- $1"
  aws cloudformation deploy --stack-name "$1" --template-file "infra/cdk.out/$1.template.json" \
    --no-fail-on-empty-changeset --tags project=foodchain-ai
}

step "3/7 Data lake (FoodChainData)"
deploy_stack FoodChainData

step "4/7 Data, models and the LLM secret"
if [ "${SKIP_DATA:-0}" = 1 ]; then echo "SKIP_DATA=1: not uploading"; else bash infra/upload_data.sh; fi
if [ "${SKIP_SECRET:-0}" = 1 ]; then echo "SKIP_SECRET=1: secret unchanged"
else python infra/put_llm_secret.py || echo "WARNING: no LLM secret stored: the agent (/chat) will not answer"; fi

step "5/7 Container images"
if [ "$PUSH" = 1 ]; then bash infra/push_images.sh "$TAG"; else echo "--tag given: using images $TAG already in ECR"; fi

step "6/7 Application stacks"
for stack in "${STACKS[@]:1}"; do
  if [ -f "infra/cdk.out/$stack.template.json" ]; then deploy_stack "$stack"; else echo "--- $stack: not in this version, skipped"; fi
done

step "7/7 Check"
WEB=$(output FoodChainApp WebUrl); API=$(output FoodChainApp ApiUrl)
code=000
for attempt in 1 2 3 4; do   # the first request after a deploy is a cold start (~35 s)
  code=$(curl -s -m 90 -o /dev/null -w "%{http_code}" "${API%/}/health" || true)
  [ "$code" = 200 ] && break
  echo "API /health: HTTP $code (attempt $attempt/4), retrying in 15 s ..."; sleep 15
done
echo
echo "Website: $WEB"
echo "API:     $API   (/health: HTTP $code)"
MACHINE=$(output FoodChainPipeline StateMachineArn)
[ -n "$MACHINE" ] && [ "$MACHINE" != None ] && echo "Price refresh: aws stepfunctions start-execution --state-machine-arn $MACHINE"
RUN_TASK=$(output FoodChainRefresh RunTaskCommand)
[ -n "$RUN_TASK" ] && [ "$RUN_TASK" != None ] && echo "Product refresh: $RUN_TASK"
if [ "$code" != 200 ]; then echo "The API does not answer yet: run  bash infra/status.sh  to see why."; exit 2; fi
echo "Load test for the report: python infra/load_test.py $API $WEB"
