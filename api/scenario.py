"""Scenarios: "cocoa +40%" → which products are exposed and how much their shelf price may change.

How the pieces combine (commodity-mapping skill):
- The pass-through model (C5) is estimated for a whole **retail category** (e.g. Spanish chocolate prices):
  category impact = cumulative shelf-price change after `horizon` months for a permanent commodity shock.
- Products in that category contain a typical share of the commodity (median exposure in its OFF category,
  e.g. 37.5% cocoa in chocolates). A product's impact is scaled by its own exposure relative to that:
      product impact ≈ category impact × product exposure / typical exposure
- Only commodities whose model is `reliable` (beats every baseline on held-out data, positive effect) get a
  price impact; for the others the response lists exposure only and says why.
"""

import json
from functools import lru_cache
from pathlib import Path

import yaml

from api import config, products
from models.passthrough.model import PassThrough, impulse_response

TAXONOMY = Path(__file__).resolve().parents[1] / "data" / "taxonomy" / "commodities.yaml"
MIN_EXPOSURE_PCT = 1.0  # a product counts as "exposed" from 1% of the commodity (every tool and endpoint)
METHOD_NOTE = (
    "Pass-through is estimated per retail category (Eurostat index for Spain) and scaled by each product's "
    "commodity exposure relative to the category's typical exposure. It is an estimate, not a forecast of a "
    "specific product's price."
)


class UnknownCommodity(Exception):
    pass


@lru_cache(maxsize=1)
def taxonomy() -> dict[str, dict]:
    commodities = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))["commodities"]
    return {c["id"]: c for c in commodities}


def passthrough_path() -> str:
    return f"{config.MODELS_DIR.rstrip('/')}/passthrough/artifacts/passthrough.json"


def load_models() -> dict[str, dict]:
    """passthrough.json from models/passthrough/train.py (local or S3). Empty if not trained yet."""
    try:
        content = products.cursor().execute("SELECT content FROM read_text(?)", [passthrough_path()]).fetchone()[0]
    except Exception:
        return {}
    return json.loads(content)


def typical_exposure(commodity: str) -> float | None:
    """Median exposure among products in the commodity's retail category (OFF category tag)."""
    tag = taxonomy()[commodity]["prices"]["hicp"].get("off_category")
    if not tag:
        return None
    row = products.cursor().execute(
        """
        SELECT median(e.exposure_pct)::DOUBLE FROM exposure e JOIN products p USING (code)
        WHERE e.commodity = $c AND list_contains(p.categories_tags, $tag)
        """,
        {"c": commodity, "tag": tag},
    ).fetchone()
    return row[0]


def list_commodities() -> list[dict]:
    models = load_models()
    counts = dict(products.cursor().execute(
        "SELECT commodity, count(*) FROM exposure WHERE exposure_pct >= $m GROUP BY 1", {"m": MIN_EXPOSURE_PCT}
    ).fetchall())
    return [
        {
            "id": cid,
            "name": c["name"],
            "exposed_products": counts.get(cid, 0),
            "price_model_reliable": bool(models.get(cid, {}).get("reliable", False)),
            "retail_category": c["prices"]["hicp"]["label"],
        }
        for cid, c in taxonomy().items()
    ]


def run_scenario(commodity: str, shock_pct: float, horizon_months: int = 12, limit: int = 25,
                 min_exposure_pct: float = MIN_EXPOSURE_PCT) -> dict:
    if commodity not in taxonomy():
        raise UnknownCommodity(commodity)
    info = taxonomy()[commodity]
    model_info = load_models().get(commodity)
    reliable = bool(model_info and model_info.get("reliable"))
    reference = typical_exposure(commodity)

    category = {
        "retail_index": info["prices"]["hicp"]["code"],
        "label": info["prices"]["hicp"]["label"],
        "typical_exposure_pct": round(reference, 1) if reference else None,
        "price_model_reliable": reliable,
        "impact_pct": None,
        "impact_path_pct": None,
        "long_run_elasticity": None,
    }
    if reliable and reference:
        model = PassThrough.from_dict({k: model_info[k] for k in ("commodity", "lags", "intercept", "b", "r", "f")})
        path = impulse_response(model, shock_pct, horizon_months)
        category |= {
            "impact_pct": round(path[-1], 2),
            "impact_path_pct": [round(x, 2) for x in path],
            "long_run_elasticity": round(model_info["long_run_elasticity"], 3),
        }

    con = products.cursor()
    total = con.execute(
        "SELECT count(*) FROM exposure WHERE commodity = $c AND exposure_pct >= $m",
        {"c": commodity, "m": min_exposure_pct},
    ).fetchone()[0]
    rows = con.execute(
        """
        SELECT e.code, p.name, p.brands, p.categories_tags[-1] AS category, e.exposure_pct::DOUBLE,
               e.declared_share::DOUBLE
        FROM exposure e JOIN products p USING (code)
        WHERE e.commodity = $c AND e.exposure_pct >= $m
          AND coalesce(trim(p.name), '') <> ''   -- no name in any language: counted above, not listed (QA-25)
        ORDER BY e.exposure_pct DESC, e.code
        LIMIT $limit
        """,
        {"c": commodity, "m": min_exposure_pct, "limit": limit},
    ).fetchall()

    impact = category["impact_pct"]
    product_rows = [
        {
            "code": code, "name": name, "brands": brands, "category": cat,
            "exposure_pct": round(exposure, 1),
            "declared_share": declared,
            "estimated_price_change_pct": round(impact * exposure / reference, 2) if impact is not None else None,
        }
        for code, name, brands, cat, exposure, declared in rows
    ]
    note = METHOD_NOTE if impact is not None else (
        f"No reliable pass-through model for {info['name'].lower()} yet (it does not beat simple baselines on "
        "2024–2026 data), so only exposure is shown."
    )
    return {
        "commodity": commodity, "name": info["name"], "shock_pct": shock_pct, "horizon_months": horizon_months,
        "category": category, "exposed_products": total, "products": product_rows, "note": note,
    }
