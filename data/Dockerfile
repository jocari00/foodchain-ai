# Monthly price ingestion (data/ingest_lambda.py) as an AWS Lambda container image (Python runtime base image).
# Build from the repo root:  docker build -f data/Dockerfile -t foodchain-ingest .
FROM public.ecr.aws/lambda/python:3.12

COPY data/requirements-ingest.txt .
RUN pip install --no-cache-dir -r requirements-ingest.txt

# DuckDB extensions for S3, installed at build time (Lambda's filesystem is read-only except /tmp).
ENV HOME=/opt/duckdb-home
RUN mkdir -p $HOME && python -c "import duckdb; duckdb.sql('INSTALL httpfs; INSTALL aws')"

# The scripts use paths relative to the repo root (data/taxonomy/...); Lambda runs in LAMBDA_TASK_ROOT.
COPY data/*.py ${LAMBDA_TASK_ROOT}/
COPY data/taxonomy/commodities.yaml ${LAMBDA_TASK_ROOT}/data/taxonomy/commodities.yaml
ENV WRITE_REPORT=0
CMD ["ingest_lambda.handler"]
