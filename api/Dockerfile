# FoodChain AI API as an AWS Lambda container image (Learner Lab: no API Gateway setup needed, function URL).
# Build from the repo root:  docker build -f api/Dockerfile -t foodchain-api .
# Run locally:               docker run --rm -p 8080:8080 -v "$PWD/data:/data" -v "$PWD/models:/models" \
#                              -e DATA_DIR=/data -e MODELS_DIR=/models foodchain-api
FROM public.ecr.aws/docker/library/python:3.11-slim

# AWS Lambda Web Adapter: turns Lambda invocations into plain HTTP requests to uvicorn.
# Outside Lambda it does nothing, so the same image runs locally.
COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter

WORKDIR /app
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# DuckDB extensions for S3 (httpfs + aws credential chain). Lambda's filesystem is read-only except /tmp,
# so install them at build time into a fixed home directory.
ENV HOME=/opt/duckdb-home
RUN mkdir -p $HOME && python -c "import duckdb; duckdb.sql('INSTALL httpfs; INSTALL aws')"

COPY api/ api/
COPY models/__init__.py models/__init__.py
COPY models/passthrough/__init__.py models/passthrough/model.py models/passthrough/
COPY models/substitutes/__init__.py models/substitutes/finder.py models/substitutes/
COPY models/flavor/__init__.py models/flavor/similarity.py models/flavor/
COPY data/taxonomy/commodities.yaml data/taxonomy/commodities.yaml
COPY models/functions/__init__.py models/functions/rules.py models/functions/
COPY data/taxonomy/functions.yaml data/taxonomy/functions.yaml
COPY models/optimizer/__init__.py models/optimizer/nutriscore.py models/optimizer/recipe.py models/optimizer/ga.py models/optimizer/context.py models/optimizer/substitutions.yaml models/optimizer/
COPY data/commodity_rules.py data/commodity_rules.py
COPY data/ingredient_quality.py data/ingredient_quality.py

ENV PORT=8080 AWS_LWA_READINESS_CHECK_PATH=/health
EXPOSE 8080
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]
