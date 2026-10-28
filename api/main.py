"""FoodChain AI backend. Each model will be exposed as an endpoint here."""

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from pydantic import BaseModel, Field

from api import config, products, scenario
from models.substitutes import finder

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


@app.get("/products/{code}/substitutes")
def get_substitutes(code: str, commodity: str = "cocoa", limit: int = Query(5, ge=1, le=20)):
    """Less-exposed alternatives: same category, closest nutrition, clearly lower exposure to `commodity`."""
    if commodity not in scenario.taxonomy():
        raise HTTPException(status_code=404, detail=f"Unknown commodity {commodity!r}")
    try:
        result = finder.find(products.cursor(), code, commodity, limit)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail=f"No product with code {code}")
    return result


class ScenarioRequest(BaseModel):
    commodity: str = Field(examples=["cocoa"])
    shock_pct: float = Field(ge=-90, le=500, description="Permanent change of the world price, in %")
    horizon_months: int = Field(12, ge=0, le=24)
    limit: int = Field(25, ge=1, le=200)


@app.get("/commodities")
def list_commodities():
    """Commodities in scope, how many products are exposed, and whether the price model is reliable."""
    try:
        return {"commodities": scenario.list_commodities()}
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.post("/scenario")
def run_scenario(req: ScenarioRequest):
    """\"Cocoa +40%\" → most exposed products and their estimated shelf-price change."""
    try:
        return scenario.run_scenario(req.commodity, req.shock_pct, req.horizon_months, req.limit)
    except scenario.UnknownCommodity:
        raise HTTPException(status_code=404, detail=f"Unknown commodity {req.commodity!r}")
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
