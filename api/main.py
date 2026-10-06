"""FoodChain AI backend. Each model will be exposed as an endpoint here."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api import config

app = FastAPI(title="FoodChain AI API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    """Used by the front end and the deploy platform to check the API is up."""
    return {"status": "ok"}


@app.get("/hello")
def hello(name: str = "world"):
    return {"message": f"Hello, {name}! FoodChain AI API is running."}
