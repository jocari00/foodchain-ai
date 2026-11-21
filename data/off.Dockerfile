# Weekly Open Food Facts refresh (data/off_refresh.py) as an ECS Fargate task image.
# Build from the repo root:  docker build -f data/off.Dockerfile -t foodchain-off .
# Run locally (scratch DATA_DIR, not your real ./data):
#   docker run --rm -v "$PWD/data-scratch:/app/data-scratch" -e DATA_DIR=./data-scratch foodchain-off
FROM python:3.12-slim

WORKDIR /app
COPY data/requirements-ingest.txt .
# boto3: reads the HF token from Secrets Manager and uploads the S3 mirror; huggingface_hub + hf_xet: downloads the
# dump with the token on every request (HF answers 429 to AWS addresses otherwise, #107)
RUN pip install --no-cache-dir -r requirements-ingest.txt boto3 "huggingface_hub>=0.30" hf_xet

# DuckDB extensions installed at build time: httpfs reads the remote Parquet and S3, aws finds the task's credentials.
RUN python -c "import duckdb; duckdb.sql('INSTALL httpfs; INSTALL aws')"

# Same layout as the repo: the scripts use paths relative to the repo root (data/taxonomy/...).
COPY data/*.py data/
COPY data/taxonomy/commodities.yaml data/taxonomy/commodities.yaml

# No docs/DATA_REPORT.md on the task; print logs as they happen (CloudWatch).
ENV WRITE_REPORT=0 PYTHONUNBUFFERED=1
CMD ["python", "data/off_refresh.py"]
