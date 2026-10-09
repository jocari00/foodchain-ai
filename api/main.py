"""FoodChain AI backend. Each model will be exposed as an endpoint here."""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from api import config, products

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


@app.get("/products/search")
def search_products(q: str = Query(min_length=2), limit: int = Query(20, ge=1, le=100)):
    """Products sold in Spain (with an ingredient list) whose name or brand contains `q`."""
    try:
        return {"query": q, "results": products.search_products(q, limit)}
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/products/{code}")
def get_product(code: str):
    """One product: ingredients (with estimated %), nutrition per 100 g, category, Nutri-Score."""
    try:
        product = products.get_product(code)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    if product is None:
        raise HTTPException(status_code=404, detail=f"No product with code {code}")
    return product
