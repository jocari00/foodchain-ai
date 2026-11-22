"""FoodChain Radar: the data behind the dashboard (read-only, local or S3).

    GET /radar                          per commodity: world price (EUR) history, 1 / 12-month change, the Spanish
                                        retail index it feeds, exposed products, whether the price model is reliable
    GET /commodities/{id}/backtest      C5 on held-out months: actual vs model-simulated shelf-price index, with the
                                        world price on the same base (the "2024 cocoa" chart)
    GET /risk                           C4 supply-shock detector: bad-harvest probability per producing country

Sources: ${DATA_DIR}/clean/commodity_prices.parquet and hicp.parquet (data/), ${MODELS_DIR}/passthrough/artifacts/
backtest.parquet (models/passthrough) and ${MODELS_DIR}/shock_detector/artifacts/model.json (models/shock_detector).
Data changes once a month, so results are cached for the life of the process.
"""

import json
from datetime import timedelta
from functools import lru_cache

import duckdb

from api import config, products, scenario
from data import commodity_rules

HISTORY_MONTHS = 60
DERIVED_HICP_CODE = "CP01151_EXCL_CP011513"  # sunflower oil proxy built by data/hicp.py ("code: derived")

# Producing countries the shock detector covers (C4, cocoa first). Coordinates for the map: capital-ish centroid.
PRODUCERS = {
    "CIV": {"name": "Côte d'Ivoire", "commodity": "cocoa", "lat": 7.5, "lon": -5.5, "world_share_pct": 40},
    "GHA": {"name": "Ghana", "commodity": "cocoa", "lat": 7.9, "lon": -1.0, "world_share_pct": 14},
}


def _connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    if config.DATA_DIR.startswith("s3://") or config.MODELS_DIR.startswith("s3://"):
        con.sql("INSTALL httpfs; LOAD httpfs; CREATE SECRET (TYPE s3, PROVIDER credential_chain)")
    return con


def _data(*parts: str) -> str:
    return "/".join([config.DATA_DIR.rstrip("/"), *parts])


def _model(*parts: str) -> str:
    return "/".join([config.MODELS_DIR.rstrip("/"), *parts])


def _pct(new: float | None, old: float | None) -> float | None:
    return round((new / old - 1) * 100, 1) if new and old else None


def _series(rows) -> list[dict]:
    return [{"date": str(d)[:7], "value": round(float(v), 3)} for d, v in rows]


@lru_cache(maxsize=1)
def radar() -> dict:
    con = _connect()
    models = scenario.load_models()
    counts = dict(products.cursor().execute(
        "SELECT commodity, count(*) FROM exposure WHERE exposure_pct >= $m GROUP BY 1",
        {"m": scenario.MIN_EXPOSURE_PCT}).fetchall())
    out = []
    as_of = None
    for cid, info in scenario.taxonomy().items():
        prices = con.execute(
            f"""SELECT date, price_eur, unit_eur FROM '{_data("clean", "commodity_prices.parquet")}'
                WHERE commodity = $c AND is_main AND price_eur IS NOT NULL ORDER BY date""", {"c": cid}).fetchall()
        hicp = info["prices"]["hicp"]
        code = DERIVED_HICP_CODE if hicp["code"] == "derived" else hicp["code"]
        retail = con.execute(
            f"""SELECT date, "index" FROM '{_data("clean", "hicp.parquet")}'
                WHERE coicop = $code AND geo = 'ES' ORDER BY date""", {"code": code}).fetchall()
        if not prices:
            continue
        latest_date, latest_price, unit = prices[-1]
        as_of = max(as_of or str(latest_date)[:7], str(latest_date)[:7])
        by_offset = lambda rows, k: rows[-1 - k][1] if len(rows) > k else None  # noqa: E731
        model = models.get(cid, {})
        out.append({
            "id": cid,
            "name": info["name"],
            "price": {
                "latest_month": str(latest_date)[:7],
                "value": round(float(latest_price), 3),
                "unit": unit,
                "change_1m_pct": _pct(latest_price, by_offset(prices, 1)),
                "change_12m_pct": _pct(latest_price, by_offset(prices, 12)),
                "history": _series((d, p) for d, p, _ in prices[-HISTORY_MONTHS:]),
            },
            "retail": {
                "code": code,
                "label": hicp["label"],
                "latest_month": str(retail[-1][0])[:7] if retail else None,
                "change_12m_pct": _pct(retail[-1][1], by_offset(retail, 12)) if retail else None,
                "history": _series(retail[-HISTORY_MONTHS:]),
            },
            "exposed_products": counts.get(cid, 0),
            "price_model_reliable": bool(model.get("reliable", False)),
            "long_run_elasticity": round(model["long_run_elasticity"], 3) if model.get("long_run_elasticity") else None,
            "supply_risk": [r for r in risk()["countries"] if r["commodity"] == cid] or None,
        })
    return {"as_of": as_of, "commodities": out}


@lru_cache(maxsize=8)
def backtest(commodity: str) -> dict:
    if commodity not in scenario.taxonomy():
        raise scenario.UnknownCommodity(commodity)
    con = _connect()
    try:
        rows = con.execute(
            f"""SELECT date, actual_index, simulated_index FROM '{_model("passthrough", "artifacts", "backtest.parquet")}'
                WHERE commodity = $c ORDER BY date""", {"c": commodity}).fetchall()
    except duckdb.Error:
        rows = []
    if not rows:
        return {"commodity": commodity, "months": [], "note": "No backtest for this commodity yet."}
    start = rows[0][0]
    # World price on the same base: the month before the test window = 100 (like models/passthrough/plot_backtest.py).
    prices = con.execute(
        f"""SELECT date, price_eur FROM '{_data("clean", "commodity_prices.parquet")}'
            WHERE commodity = $c AND is_main AND date >= $start - INTERVAL 1 MONTH AND date <= $end ORDER BY date""",
        {"c": commodity, "start": start, "end": rows[-1][0]}).fetchall()
    base = prices[0][1] if prices else None
    world = {str(d)[:7]: round(p / base * 100, 1) for d, p in prices} if base else {}
    months = [{"date": str(start - timedelta(days=1))[:7], "actual": 100.0, "model": 100.0, "world": 100.0}]
    as_index = lambda v: round(v * 100, 1) if v is not None else None  # noqa: E731
    months += [{"date": str(d)[:7], "actual": as_index(a), "model": as_index(m), "world": world.get(str(d)[:7])}
               for d, a, m in rows]
    last = next((m for m in reversed(months) if m["actual"] is not None and m["model"] is not None), months[0])
    model = scenario.load_models().get(commodity, {})
    return {
        "commodity": commodity,
        "name": scenario.taxonomy()[commodity]["name"],
        "months": months,
        "through": last["date"],
        "actual_change_pct": round(last["actual"] - 100, 1),
        "model_change_pct": round(last["model"] - 100, 1),
        "world_change_pct": round(last["world"] - 100, 1) if last["world"] else None,
        "test_mae_pp": round(model["test_mae_pp"], 3) if model.get("test_mae_pp") else None,
        "best_baseline_mae_pp": round(model["best_baseline_mae_pp"], 3) if model.get("best_baseline_mae_pp") else None,
        "price_model_reliable": bool(model.get("reliable", False)),
    }


@lru_cache(maxsize=1)
def risk() -> dict:
    """C4: probability that next harvest is bad (production > 1 sd below trend), per producing country."""
    try:
        content = _connect().execute("SELECT content FROM read_text(?)",
                                     [_model("shock_detector", "artifacts", "model.json")]).fetchone()[0]
        model = json.loads(content)
    except Exception:  # noqa: BLE001 (missing file locally or on S3: the dashboard shows "no forecast yet")
        return {"countries": [], "model": None}
    countries = []
    for key, probability in model.get("forecast_bad_harvest_probability", {}).items():
        iso, year = key.split()
        info = PRODUCERS.get(iso, {"name": iso, "commodity": "cocoa", "lat": None, "lon": None})
        countries.append({"iso3": iso, "year": int(year), "bad_harvest_probability": round(probability, 3), **info})
    auc = model.get("auc", {})
    return {
        "countries": countries,
        "model": {
            "auc": round(auc.get("model", 0), 3) if auc else None,
            "baselines_auc": {k: round(v, 3) for k, v in auc.items() if k != "model"},
            "drivers": model.get("coefficients_standardised", {}),
        },
    }


def product_exposure(code: str, shock_pct: float = 40, horizon_months: int = 12) -> dict | None:
    """One product: its content of each commodity and, where the price model is reliable, the estimated shelf-price
    change if that commodity's world price moves by `shock_pct` (same method as POST /scenario)."""
    con = products.cursor()
    if not con.execute("SELECT 1 FROM products WHERE code = $c", {"c": code}).fetchone():
        return None
    rows = con.execute(
        "SELECT commodity, exposure_pct::DOUBLE, declared_share::DOUBLE FROM exposure WHERE code = $c "
        "AND exposure_pct > 0 ORDER BY exposure_pct DESC", {"c": code}).fetchall()
    models = scenario.load_models()
    out = []
    for commodity, exposure, declared in rows:
        if commodity not in scenario.taxonomy():
            continue
        info = models.get(commodity, {})
        impact = None
        if info.get("reliable"):
            reference = scenario.typical_exposure(commodity)
            model = scenario.PassThrough.from_dict({k: info[k] for k in ("commodity", "lags", "intercept", "b", "r", "f")})
            category = scenario.impulse_response(model, shock_pct, horizon_months)[-1]
            impact = round(category * exposure / reference, 2) if reference else None
        out.append({
            "commodity": commodity,
            "name": scenario.taxonomy()[commodity]["name"],
            "exposure_pct": round(exposure, 1),
            "declared_share": declared,
            "price_model_reliable": bool(info.get("reliable")),
            "estimated_price_change_pct": impact,
        })
    return {"code": code, "shock_pct": shock_pct, "horizon_months": horizon_months, "commodities": out,
            "unreadable": not rows and _mentions_a_commodity(con, code)}


def _mentions_a_commodity(con, code: str) -> bool:
    """True when the ingredient list names a commodity but the exposure table has no row for the product: the list was
    too garbled to estimate shares (data/exposure.py hides it, QA2-19). The page then says so instead of "no cocoa"."""
    raw = con.execute("SELECT ingredients FROM products WHERE code = $c", {"c": code}).fetchone()
    try:
        items = json.loads(raw[0]) if raw and raw[0] else []
    except (TypeError, ValueError):
        return False
    stack = list(items)
    while stack:
        item = stack.pop()
        if not isinstance(item, dict):
            continue
        if commodity_rules.link(item.get("text"), item.get("id")):
            return True
        stack.extend(item.get("ingredients") or [])
    return False
