"""Settings read from environment variables (.env locally).

Storage paths are config values so the project can move to S3 later.
"""

import os

from dotenv import load_dotenv

load_dotenv()

DATA_DIR = os.getenv("DATA_DIR", "./data")
MODELS_DIR = os.getenv("MODELS_DIR", "./models")

# Comma-separated list of front-end origins allowed to call the API.
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
