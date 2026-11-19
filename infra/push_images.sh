#!/usr/bin/env bash
# Build the API and web container images and push them to ECR (Learner Lab: the console user can push;
# LabRole can only read). Run from the repo root with fresh lab credentials:  bash infra/push_images.sh
# Prints the image tag to deploy (the current git commit by default).
set -euo pipefail
cd "$(dirname "$0")/.."   # repo root

REGION=${AWS_REGION:-us-east-1}
TAG=${1:-$(git rev-parse --short HEAD)}
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"

aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY"

# Lambda pulls the image itself: allow it in the repository policy (a resource policy, not IAM).
LAMBDA_PULL='{"Version":"2012-10-17","Statement":[{"Sid":"LambdaPull","Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":["ecr:BatchGetImage","ecr:GetDownloadUrlForLayer"]}]}'

# linux/amd64 to match the functions (also when building on an ARM Mac). With BuildKit (Docker Desktop),
# disable the provenance manifest: Lambda rejects multi-manifest image indexes. The legacy builder adds none.
build() {
  if docker buildx version >/dev/null 2>&1; then
    docker buildx build --platform linux/amd64 --provenance=false --load "$@"
  else
    docker build --platform linux/amd64 "$@"
  fi
}

for name in api web ingest off; do  # off: Fargate OFF refresh (data/off.Dockerfile)
  repo="foodchain-$name"
  aws ecr describe-repositories --region "$REGION" --repository-names "$repo" >/dev/null 2>&1 \
    || aws ecr create-repository --region "$REGION" --repository-name "$repo" >/dev/null
  aws ecr set-repository-policy --region "$REGION" --repository-name "$repo" --policy-text "$LAMBDA_PULL" >/dev/null

  if [ "$name" = api ]; then
    build -f api/Dockerfile -t "$REGISTRY/$repo:$TAG" .
  elif [ "$name" = off ]; then
    build -f data/off.Dockerfile -t "$REGISTRY/$repo:$TAG" .
  elif [ "$name" = ingest ]; then
    build -f data/Dockerfile -t "$REGISTRY/$repo:$TAG" .
  else
    build -t "$REGISTRY/$repo:$TAG" web
  fi
  docker push "$REGISTRY/$repo:$TAG"
done

echo
echo "Pushed tag $TAG. Deploy with:"
echo "  cd infra && npx aws-cdk@2 deploy FoodChainApp -c image_tag=$TAG"
