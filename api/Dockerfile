# Build from the repo root: docker build -f api/Dockerfile -t foodchain-api .
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY api/ api/

# Most hosting platforms (Render, Railway, App Runner) set PORT.
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]
