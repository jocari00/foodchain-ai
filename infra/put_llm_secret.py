"""Store the LLM API keys (and HF_TOKEN, if set) from .env in AWS Secrets Manager (secret
`foodchain/llm-api-keys`), for the API Lambda and the Fargate product refresh.

The keys are never printed or passed on a command line. Run from the repo root with fresh lab credentials:
    python infra/put_llm_secret.py
Rerun it to replace the keys. Cost: $0.40 per secret per month.
"""

import json
import os
import sys
from pathlib import Path

import boto3
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stacks.app_stack import LLM_SECRET_NAME  # noqa: E402

load_dotenv()
keys = {
    "GROQ_API_KEY": os.getenv("GROQ_API_KEY") or (os.getenv("LLM_API_KEY") if os.getenv("LLM_PROVIDER", "groq") == "groq" else ""),
    "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY") or (os.getenv("LLM_API_KEY") if os.getenv("LLM_PROVIDER") == "gemini" else ""),
    # Hugging Face read token for the Fargate product refresh (anonymous downloads get HTTP 429 on AWS, #88)
    "HF_TOKEN": os.getenv("HF_TOKEN", ""),
}
keys = {k: v for k, v in keys.items() if v}
if not keys:
    sys.exit("No LLM keys found in .env (GROQ_API_KEY / GEMINI_API_KEY / LLM_API_KEY).")

client = boto3.client("secretsmanager", region_name=os.getenv("AWS_REGION", "us-east-1"))
try:
    client.put_secret_value(SecretId=LLM_SECRET_NAME, SecretString=json.dumps(keys))
    action = "updated"
except client.exceptions.ResourceNotFoundException:
    client.create_secret(Name=LLM_SECRET_NAME, SecretString=json.dumps(keys))
    action = "created"
print(f"Secret {LLM_SECRET_NAME} {action} with {', '.join(sorted(keys))} (values not shown).")
