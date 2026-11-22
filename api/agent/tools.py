"""The agent's tools: thin wrappers around the same code the API endpoints use.

Each tool returns a small JSON-able dict (the LLM pays for every token it reads). Failures are returned as
{"error": "..."} instead of raised, so the agent can read them and tell the user, instead of crashing.
"""

import re
from fastapi import HTTPException

from api import copilot, flavor, functions, i18n, products, radar, scenario
from models.substitutes import finder

MAX_PRODUCTS = 10  # rows any tool returns to the LLM
MAX_TEXT = 600  # characters of an ingredient list

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_products",
            "description": "Find food products sold in Spain by name or brand (e.g. 'nocilla', 'chocolate negro'). "
                           "Returns barcode, name, brand, category and Nutri-Score.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Text contained in the product name or brand"},
                    "limit": {"type": "integer", "description": f"Max results, 1-{MAX_PRODUCTS}"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_product",
            "description": "Details of one product by barcode: ingredient list, category, Nutri-Score and its "
                           "exposure to each commodity (% of the product made from cocoa, coffee, sugar, wheat "
                           "or sunflower oil).",
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string", "description": "Barcode from search_products"}},
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_commodities",
            "description": "The commodities in scope, how many products are exposed to each (>= 1% of the "
                           "commodity), and whether the price pass-through model is reliable enough to estimate "
                           "shelf-price impacts. Does not answer what-if questions: use run_scenario for those.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_scenario",
            "description": "What-if: a permanent change of a commodity's world price (e.g. cocoa +40%). Call it for "
                           "every question about a commodity price change. Returns the "
                           "estimated shelf-price change of its retail category after N months (only if the price "
                           "model is reliable), and the most exposed products with their exposure and estimated "
                           "price change.",
            "parameters": {
                "type": "object",
                "properties": {
                    "commodity": {"type": "string", "enum": ["cocoa", "coffee", "sugar", "wheat", "sunflower_oil"]},
                    "shock_pct": {"type": "number", "description": "World price change in %, -90 to 500"},
                    "horizon_months": {"type": "integer", "description": "Months after the shock, 0-24 (default 12)"},
                    "limit": {"type": "integer", "description": f"Products to return, 1-{MAX_PRODUCTS}"},
                },
                "required": ["commodity", "shock_pct"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_substitutes",
            "description": "Less-exposed alternatives to one product: products of the same category with the "
                           "closest nutrition per 100 g and clearly less of the commodity (at least 5 points and "
                           "20% lower). Returns each alternative's exposure and how many points lower it is.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Barcode from search_products"},
                    "commodity": {"type": "string", "enum": ["cocoa", "coffee", "sugar", "wheat", "sunflower_oil"]},
                    "limit": {"type": "integer", "description": f"Alternatives to return, 1-{MAX_PRODUCTS}"},
                },
                "required": ["code", "commodity"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "similar_flavor",
            "description": "Ingredients whose flavor is most similar to one ingredient (they share flavor "
                           "compounds, FlavorDB data): candidates to replace it in a recipe without changing the "
                           "taste much. Refined sugars, oils and starches come back as flavor-neutral. Covers about "
                           "400 base ingredients; say so when one is not covered.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ingredient": {"type": "string", "description": "Ingredient name in English, e.g. 'cocoa', "
                                                                    "'hazelnut', 'butter'"},
                    "limit": {"type": "integer", "description": "Ingredients to return, 1-10"},
                },
                "required": ["ingredient"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "harvest_risk",
            "description": "Supply-shock early warning (C4): the estimated probability that the next harvest is bad "
                           "(production clearly below trend) in each main producing country, from climate and El Niño "
                           "signals. Only cocoa (Côte d'Ivoire, Ghana) is covered. The model is indicative: it does not "
                           "beat 'last year was bad' (see model.auc vs baselines_auc).",
            "parameters": {
                "type": "object",
                "properties": {"commodity": {"type": "string", "enum": ["cocoa", "coffee", "sugar", "wheat",
                                                                      "sunflower_oil"]}},
                "required": ["commodity"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ingredient_functions",
            "description": "What ingredients DO in a recipe (C6): sweetener, fat, structure, protein, emulsifier, "
                           "thickener/gelling, leavening, flavouring, colour, preservative, antioxidant, acidity "
                           "regulator. Pass the ingredient texts as written on Spanish labels when you can (e.g. "
                           "'lecitina de soja', 'azúcar'): the classifier knows Spanish label text best.",
            "parameters": {
                "type": "object",
                "properties": {"ingredients": {"type": "array", "items": {"type": "string"},
                                               "description": "1-20 ingredient texts"}},
                "required": ["ingredients"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "reformulate",
            "description": "Reformulation Copilot (C9): proposes changes to a product's recipe (ingredient shares) "
                           "that improve its Nutri-Score and/or cut a commodity, keeping every ingredient function. "
                           "Nutrition is ESTIMATED, so the new grade is indicative: always tell the user the caveats.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Barcode from search_products"},
                    "goal": {"type": "string", "enum": ["nutriscore", "exposure", "both"],
                             "description": "nutriscore = healthier, exposure = less of a commodity, both (default)"},
                    "commodity": {"type": "string", "enum": ["cocoa", "coffee", "sugar", "wheat", "sunflower_oil"],
                                  "description": "Commodity to cut; default: the product's most exposed one"},
                },
                "required": ["code"],
            },
        },
    },
]


def search_products(query: str, limit: int = 5, lang: i18n.Lang = "en") -> dict:
    if len(query.strip()) < 2:
        return {"error": "query must have at least 2 characters"}
    results = i18n.search_response({"results": products.search_products(query.strip(), _clamp(limit, 1, MAX_PRODUCTS))},
                                   lang)["results"]
    # Each hit's commodity shares, in one query, so a question about many products doesn't need get_product for every
    # hit (an open question used to chain 10 get_product calls and time out, QA5-1).
    codes = [r["code"] for r in results if r.get("code")]
    shares: dict[str, dict] = {}
    if codes:
        rows = products.cursor().execute(
            "SELECT code, commodity, round(exposure_pct, 1)::DOUBLE FROM exposure WHERE code IN (SELECT unnest($codes))",
            {"codes": codes}).fetchall()
        for code, commodity, pct in rows:
            shares.setdefault(code, {})[i18n.commodity_name(commodity, lang)] = pct
    for r in results:
        r["commodity_exposure_pct"] = shares.get(r.get("code"), {})
    return {"query": query, "results": results, "note": None if results else "No product matches this text."}


def get_product(code: str, lang: i18n.Lang = "en") -> dict:
    product = products.get_product(str(code))
    if product is None:
        return {"error": f"No product with barcode {code}"}
    product = i18n.product_response(product, lang)
    exposure = products.cursor().execute(
        "SELECT commodity, round(exposure_pct, 1)::DOUBLE, round(declared_share, 2)::DOUBLE "
        "FROM exposure WHERE code = $code ORDER BY exposure_pct DESC",
        {"code": str(code)},
    ).fetchall()
    text = re.sub(r"<[^>]+>", "", product["ingredients_text"] or "")  # OFF marks allergens with <span> (QA5-6)
    return {
        "code": product["code"],
        "name": product["name"],
        "brands": product["brands"],
        "category": product["categories"][-1] if product["categories"] else None,
        "nutriscore": product["nutriscore"],
        "ingredients_text": text[:MAX_TEXT] + ("…" if len(text) > MAX_TEXT else ""),
        "commodity_exposure": [
            {"commodity": c, "commodity_name": i18n.commodity_name(c, lang), "exposure_pct": pct,
             "share_backed_by_declared_pct": share}
            for c, pct, share in exposure
        ],
        "note": None if exposure else "None of the five commodities in scope was found in its ingredients.",
    }


def list_commodities(lang: i18n.Lang = "en") -> dict:
    return {"commodities": scenario.list_commodities()}


def run_scenario(commodity: str, shock_pct: float, horizon_months: int = 12, limit: int = 5,
                 lang: i18n.Lang = "en") -> dict:
    if not -90 <= float(shock_pct) <= 500:
        return {"error": "shock_pct must be between -90 and 500"}
    result = i18n.scenario_response(scenario.run_scenario(
        commodity, float(shock_pct), _clamp(horizon_months, 0, 24), _clamp(limit, 1, MAX_PRODUCTS)
    ), lang)
    category = result["category"]
    return {
        "commodity": result["commodity"],
        "commodity_name": result["name"],
        "shock_pct": result["shock_pct"],
        "horizon_months": result["horizon_months"],
        "retail_category": category["label"],
        "price_model_reliable": category["price_model_reliable"],
        "category_price_change_pct": category["impact_pct"],
        "typical_exposure_pct": category["typical_exposure_pct"],
        "exposed_products": result["exposed_products"],
        "most_exposed": [
            {k: p[k] for k in ("code", "name", "brands", "exposure_pct", "estimated_price_change_pct")}
            for p in result["products"]
        ],
        "note": result["note"],
    }


def find_substitutes(code: str, commodity: str, limit: int = 5, lang: i18n.Lang = "en") -> dict:
    if commodity not in scenario.taxonomy():
        raise scenario.UnknownCommodity(commodity)
    result = finder.find(products.cursor(), str(code), commodity, _clamp(limit, 1, MAX_PRODUCTS))
    if result is None:
        return {"error": f"No product with barcode {code}"}
    result = i18n.substitutes_response({**result, "commodity": commodity}, lang)
    return {
        "code": result["code"],
        "commodity": commodity,
        "commodity_name": i18n.commodity_name(commodity, lang),
        "product_exposure_pct": result["exposure_pct"],
        "category": result["category"],
        "substitutes": [
            {k: s[k] for k in ("code", "name", "brands", "exposure_pct", "exposure_drop_pp")}
            for s in result["substitutes"]
        ],
        "note": result["note"],
    }


def harvest_risk(commodity: str, lang: i18n.Lang = "en") -> dict:
    if commodity not in scenario.taxonomy():
        raise scenario.UnknownCommodity(commodity)
    data = radar.risk()
    if data.get("model") is None:
        return {"error": "The harvest-risk model (C4) is not available on the server right now."}
    countries = [
        {"id": c["iso3"], "country": i18n.country_name(c["name"], lang), "harvest_year": c["year"],
         "bad_harvest_probability_pct": round(100 * c["bad_harvest_probability"], 1),
         "world_share_pct": c.get("world_share_pct")}
        for c in data["countries"] if c["commodity"] == commodity
    ]
    if not countries:
        return {"commodity": commodity, "countries": [],
                "note": f"No harvest-risk model for {commodity} yet: only cocoa (Côte d'Ivoire, Ghana) is covered."}
    return {"commodity": commodity, "countries": countries, "model": data.get("model"),
            "note": "Indicative only: the model (AUC above) does not beat simply assuming last year's harvest repeats "
                    "(persistence baseline), and there are few bad years to learn from."}


def ingredient_functions(ingredients: list[str], lang: i18n.Lang = "en") -> dict:
    texts = [str(t) for t in ingredients if str(t).strip()][:20]
    if not texts:
        return {"error": "give at least one ingredient text"}
    return {"results": [functions.classify(t) for t in texts],
            "note": "C6 v0 (modest accuracy): 'rules' answers come from keywords, 'table' from the trained classifier."}


def reformulate(code: str, goal: str = "both", commodity: str | None = None, lang: i18n.Lang = "en") -> dict:
    try:
        result = copilot.reformulate(copilot.ReformulateRequest(code=str(code), goal=goal, commodity=commodity,
                                                                max_results=2), lang)
    except HTTPException as e:
        return {"error": str(e.detail)}
    original = result["original"]
    return {
        "product": result["product"]["name"], "goal": result["goal"], "commodity": result["commodity"],
        # No Nutri-Score letters: they come from estimated nutrients and agree with the real grade only 45% of the time,
        # so the agent must talk in points gained, never "estimated grade B" (QA5-2, QA-58).
        "original": {"nutri_points": original["nutri_points"],
                     "exposure_pct": original["exposure_pct"]},
        "reformulations": [
            {"changes": [{k: c[k] for k in ("name", "from_pct", "to_pct")} for c in r["changes"]],
             "points_gained": r["points_gained"],
             "exposure_cut_pp": r["exposure_cut_pp"], "why": r["why"]}
            for r in result["reformulations"]
        ],
        "caveats": result["caveats"],
        "warnings": [w["text"] for w in result.get("warnings") or []],
        "note": result["note"],
    }


def similar_flavor(ingredient: str, limit: int = 5, lang: i18n.Lang = "en") -> dict:
    try:
        result = flavor.space().similar(str(ingredient), _clamp(limit, 1, MAX_PRODUCTS))
    except flavor.DataNotAvailable as e:
        return {"error": f"Flavor data is not available on the server: {e}"}
    return result


FUNCTIONS = {
    "search_products": search_products,
    "get_product": get_product,
    "list_commodities": list_commodities,
    "run_scenario": run_scenario,
    "find_substitutes": find_substitutes,
    "similar_flavor": similar_flavor,
    "harvest_risk": harvest_risk,
    "ingredient_functions": ingredient_functions,
    "reformulate": reformulate,
}


def call(name: str, args: dict, lang: i18n.Lang = "en") -> dict:
    """Run one tool. Never raises: problems come back as {"error": ...} for the agent to explain.
    `lang` is the question's language: names, categories and generated sentences come back in it (QA-6)."""
    if name not in FUNCTIONS:
        return {"error": f"Unknown tool {name!r}. Available: {sorted(FUNCTIONS)}"}
    try:
        return FUNCTIONS[name](**{k: v for k, v in args.items() if k != "lang"}, lang=lang)
    except scenario.UnknownCommodity:
        return {"error": f"Commodity {args.get('commodity')!r} is not in scope. "
                         "In scope: cocoa, coffee, sugar, wheat, sunflower_oil."}
    except products.DataNotAvailable as e:
        return {"error": f"Product data is not available on the server: {e}"}
    except (TypeError, ValueError) as e:
        return {"error": f"Bad arguments for {name}: {e}"}


def _clamp(value, low: int, high: int) -> int:
    return max(low, min(high, int(value)))
