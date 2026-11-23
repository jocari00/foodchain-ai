"""FoodChain AI backend. Each model will be exposed as an endpoint here."""

import copy

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from typing import Literal

from pydantic import BaseModel, Field

from api import auth_config, config, copilot, flavor, functions, i18n, products, radar, scenario, watchlist
from api.agent import agent, llm
from models.substitutes import finder

app = FastAPI(title="FoodChain AI API")
app.include_router(watchlist.router)  # POST/GET/DELETE /watchlist (#67)
app.include_router(functions.router)  # GET /ingredients/functions (C6, #72)
app.include_router(copilot.router)  # POST /copilot/reformulate (C9, #76)
app.include_router(flavor.router)  # GET /ingredients/{name}/similar-flavor (C8)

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


@app.get("/auth/config")
def get_auth_config():
    """Where the web sends people to log in for the watchlist (Cognito hosted login). No secrets."""
    return auth_config.public()


@app.get("/hello")
def hello(name: str = "world"):
    return {"message": f"Hello, {name}! FoodChain AI API is running."}


@app.get("/products/search")
def search_products(q: str = Query(min_length=2), limit: int = Query(20, ge=1, le=100), lang: i18n.Lang = "en"):
    """Products sold in Spain (with an ingredient list) whose name or brand contains `q`."""
    q = q.strip()
    if len(q) < 2:  # "   " passes min_length=2; strip first (QA5-8)
        raise HTTPException(status_code=422, detail="q needs at least 2 characters besides spaces")
    try:
        return i18n.search_response({"query": q, "results": products.search_products(q, limit)}, lang)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/products/{code}")
def get_product(code: str, lang: i18n.Lang = "en"):
    """One product: ingredients (with estimated %), nutrition per 100 g, category, Nutri-Score."""
    try:
        product = products.get_product(code)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    if product is None:
        raise HTTPException(status_code=404, detail=f"No product with code {code}")
    return i18n.product_response(product, lang)


@app.get("/products/{code}/substitutes")
def get_substitutes(code: str, commodity: str = "cocoa", limit: int = Query(5, ge=1, le=20), lang: i18n.Lang = "en"):
    """Less-exposed alternatives: same category, closest nutrition, clearly lower exposure to `commodity`."""
    if commodity not in scenario.taxonomy():
        raise HTTPException(status_code=404, detail=f"Unknown commodity {commodity!r}")
    try:
        result = finder.find(products.cursor(), code, commodity, limit)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail=f"No product with code {code}")
    return i18n.substitutes_response(result, lang)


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


@app.get("/radar")
def get_radar(lang: i18n.Lang = "en"):
    """FoodChain Radar: per commodity, world price history and changes, the Spanish retail index, exposure, risk."""
    try:
        # radar() and risk() are cached: translate a copy, never the cached object.
        return i18n.radar_response(copy.deepcopy(radar.radar()), lang)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))


@app.get("/commodities/{commodity}/backtest")
def get_backtest(commodity: str):
    """C5 on held-out months: actual vs model shelf-price index and the world price, all = 100 before the test."""
    try:
        return radar.backtest(commodity)
    except scenario.UnknownCommodity:
        raise HTTPException(status_code=404, detail=f"Unknown commodity {commodity!r}")


@app.get("/products/{code}/exposure")
def get_product_exposure(code: str, shock_pct: float = Query(40, ge=-90, le=500), lang: i18n.Lang = "en"):
    """A product's content of each commodity and its estimated shelf-price change for a world price shock."""
    try:
        result = radar.product_exposure(code, shock_pct)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    if result is None:
        raise HTTPException(status_code=404, detail=f"No product with code {code}")
    return i18n.exposure_response(result, lang)


@app.get("/risk")
def get_risk(lang: i18n.Lang = "en"):
    """C4 supply-shock detector: probability of a bad next harvest per producing country, and the model's AUC."""
    return i18n.risk_response(copy.deepcopy(radar.risk()), lang)


@app.post("/scenario")
def run_scenario(req: ScenarioRequest, lang: i18n.Lang = "en"):
    """\"Cocoa +40%\" → most exposed products and their estimated shelf-price change."""
    try:
        return i18n.scenario_response(
            scenario.run_scenario(req.commodity, req.shock_pct, req.horizon_months, req.limit), lang)
    except scenario.UnknownCommodity:
        raise HTTPException(status_code=404, detail=f"Unknown commodity {req.commodity!r}")
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000, examples=["What if cocoa rises 40%?"])
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


@app.post("/agent/chat")
def agent_chat(req: ChatRequest):
    """The LLM agent (C10): answer + every tool call it made (tool, arguments, result)."""
    try:
        return agent.run(req.message, [t.model_dump() for t in req.history])
    except llm.LLMError as e:
        agent.log_event("llm_error", error=str(e)[:200])  # counted by a CloudWatch metric filter + alarm
        raise HTTPException(status_code=502, detail=f"The language model is unavailable: {e}")
