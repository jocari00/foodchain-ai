"""Reformulation Copilot (C9): propose reformulated recipes for a product.

    POST /copilot/reformulate   {"code": "8410...", "goal": "both", "commodity": "cocoa", "max_results": 3}

The product's top-level ingredients and OFF's estimated shares are the starting recipe. A genetic algorithm
(models/optimizer/ga.py) shifts shares by at most 10 points and swaps ingredients from a small substitution table, and
returns up to `max_results` recipes that pass every constraint: the C6 functions stay covered, the recipe stays plausible
(ingredient co-occurrence in OFF), and the goal improves (Nutri-Score 2023 and/or exposure to `commodity`).

Honest limits, repeated in every answer (`caveats`): nutrition is ESTIMATED from per-ingredient profiles learned on OFF
products (not measured); flavour (C8) and the BERT plausibility score (C7) are not checked in v0; the substitution
table is hand-written; a proposal is a suggestion to test, not a validated recipe.
Needs the tables written by `python models/optimizer/nutrients.py` and `python models/optimizer/context.py`
(features/ingredient_nutrients, ingredient_pairs, ingredient_tokens); without them the endpoint answers 503.
"""

import threading
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api import config, functions, i18n, products
from models.optimizer import context as optimizer_context
from models.optimizer import ga, nutriscore
from models.optimizer import recipe as R

router = APIRouter(tags=["copilot"])
BUDGET = 1500  # evaluations per request: well under a second
MIN_EXPOSURE_PCT = 5.0
MAX_UNKNOWN_SHARE = 0.5  # above this the nutrition is mostly a guess (typically one garbled OCR ingredient): refuse
NEAR_TWIN_PP = 1.0  # two proposals closer than this on every ingredient count as one
FAR_GRADE_LETTERS = 2  # warn when the estimated starting grade is this many letters or more from the printed one
KEEP_DEFINING = 0.5  # an ingredient named in the product's name or categories keeps at least this fraction of its share

_ctx: R.Context | None = None
_lock = threading.Lock()

CAVEATS = [
    "Nutrition is estimated from per-ingredient profiles learned on Open Food Facts, not measured. On held-out products "
    "the grade computed from the estimated nutrients equals the grade from the real nutrients only 45% of the time, so "
    "read the Nutri-Score change as a direction and a relative gain, not as a new letter grade.",
    "Flavour similarity (C8) and the Ingredient BERT plausibility (C7) are not checked in v0; plausibility is how often "
    "the ingredients appear together in OFF products.",
    "Swaps come from a small hand-written table. A proposal is a suggestion to test, not a validated recipe.",
]


WARNINGS = {
    "grade_far_from_official": "The grade estimated for the original recipe is two or more letters away from the grade printed on "
                              "the product, so its ingredient list or nutrient estimate is unreliable: treat these proposals "
                              "with caution.",
}


class ReformulateRequest(BaseModel):
    code: str = Field(min_length=3, max_length=40, examples=["8410000000000"])
    goal: Literal["nutriscore", "exposure", "both"] = "both"
    commodity: str | None = Field(None, description="Commodity to cut (cocoa, coffee, sugar, wheat, sunflower_oil). "
                                                    "Default: the product's most exposed one.")
    max_results: int = Field(3, ge=1, le=5)


def get_context() -> R.Context:
    global _ctx
    with _lock:
        if _ctx is None:
            try:
                _ctx = optimizer_context.load_context(config.DATA_DIR)
            except FileNotFoundError as e:
                raise HTTPException(status_code=503, detail=f"Copilot tables not built: {e}")
        return _ctx


def reset():
    global _ctx
    with _lock:
        _ctx = None


def product_recipe(product: dict) -> tuple[dict[str, float], dict[str, str]]:
    """{token: share} (sums to 1) and {token: text} from the product's top-level ingredients with an estimated %."""
    shares, texts = {}, {}
    for item in product["ingredients"]:
        pct = item.get("percent_estimate")
        token = item.get("id") or functions.normalize(item.get("text") or "")
        if not token or not pct or pct <= 0:
            continue
        shares[token] = shares.get(token, 0.0) + pct
        texts[token] = item.get("text") or token
    return R.normalize({t: s / sum(shares.values()) for t, s in shares.items()}) if shares else {}, texts


def describe(recipe: dict[str, float], ctx: R.Context, texts: dict[str, str]) -> list[dict]:
    return [{"id": t, "name": texts.get(t) or ctx.texts.get(t) or optimizer_context.token_text(t), "share_pct": round(100 * s, 1)}
            for t, s in sorted(recipe.items(), key=lambda x: -x[1])]


def changes(original: dict[str, float], candidate: dict[str, float], ctx: R.Context, texts: dict[str, str]) -> list[dict]:
    out = []
    for token in sorted(set(original) | set(candidate)):
        before, after = 100 * original.get(token, 0.0), 100 * candidate.get(token, 0.0)
        if abs(after - before) >= 0.5:
            out.append({"id": token, "name": texts.get(token) or ctx.texts.get(token) or optimizer_context.token_text(token),
                        "from_pct": round(before, 1), "to_pct": round(after, 1)})
    return sorted(out, key=lambda c: c["from_pct"] - c["to_pct"], reverse=True)


def defining_tokens(product: dict, original: dict[str, float]) -> set[str]:
    """Ingredients the product is named after: their name (hazelnut, cocoa, coffee) appears in the product's name or in
    one of its OFF categories ("cocoa-and-hazelnuts-spreads"). A reformulation must not turn the product into something
    else, so these keep most of their share (QA2-6: the Copilot removed the hazelnut from a hazelnut spread)."""
    category_words = " ".join(str(tag).split(":")[-1].replace("-", " ") for tag in product.get("categories") or [])
    title = product.get("name") or ""
    haystack = f" {functions.normalize(title + ' ' + category_words)} "
    out = set()
    for token in original:
        slug = functions.normalize(token.split(":")[-1].replace("-", " "))
        if len(slug) >= 4 and (f" {slug} " in haystack or f" {slug}s " in haystack or f" {slug}es " in haystack):
            out.add(token)
    return out


def keep_floors(defining: set[str], original: dict[str, float], commodity: str | None, ctx: R.Context) -> dict[str, float]:
    """The least share each defining ingredient must keep: half of it, except the commodity the person asked to cut
    (cutting cocoa in a cocoa spread is the goal), which only has to stay in the recipe at all."""
    return {t: 0.001 if commodity and ctx.commodity.get(t) == commodity else KEEP_DEFINING * original[t] for t in defining}

def why(changed: list[dict], gained: int, cut: float, commodity: str | None) -> str:
    down = sorted((c for c in changed if c["to_pct"] < c["from_pct"]), key=lambda c: c["to_pct"] - c["from_pct"])  # biggest drop first
    up = sorted((c for c in changed if c["to_pct"] > c["from_pct"]), key=lambda c: c["from_pct"] - c["to_pct"])  # biggest rise first (QA3: the sentence named the smallest)
    parts = []
    if down and up:
        parts.append(f"Moves {down[0]['from_pct'] - down[0]['to_pct']:.0f} points from {down[0]['name']} to {up[0]['name']}")
    effects = []
    if gained:
        effects.append(f"{abs(gained)} Nutri-Score point{'s' if abs(gained) != 1 else ''} {'better' if gained > 0 else 'worse'}")
    if commodity and cut:
        effects.append(f"{abs(cut):.0f} pp {'less' if cut > 0 else 'more'} {commodity}")
    return ". ".join(parts + ([", ".join(effects).capitalize()] if effects else [])) + ". Every original function is still covered."


@router.post("/copilot/reformulate")
def reformulate(req: ReformulateRequest, lang: i18n.Lang = "en"):
    """Reformulations of a product (C9). `lang` (en/es) changes names, generated sentences and error explanations."""
    try:
        result = _reformulate(req)
    except HTTPException as e:
        if isinstance(e.detail, str):
            e.detail = i18n.copilot_error(e.detail, lang)
        raise
    return i18n.copilot_response(result, lang)


def _reformulate(req: ReformulateRequest):
    try:
        product = products.get_product(req.code)
    except products.DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    if product is None:
        raise HTTPException(status_code=404, detail=f"No product with code {req.code}")
    original, texts = product_recipe(product)
    if len(original) < 2:
        raise HTTPException(status_code=422, detail="This product has fewer than 2 ingredients with an estimated share.")
    ctx = get_context()
    commodity = req.commodity
    if req.goal != "nutriscore" and commodity is None:
        shares = {c: R.exposure(original, ctx, c) for c in {c for c in ctx.commodity.values() if c}}
        commodity = max(shares, key=shares.get, default=None)
        if commodity is None or shares[commodity] < MIN_EXPOSURE_PCT:
            if req.goal == "exposure":
                raise HTTPException(status_code=422, detail="No commodity makes up 5% or more of this recipe: nothing to cut.")
            commodity = None
    if R.nutri_points(original, ctx) is None:
        raise HTTPException(status_code=422, detail="The nutrition of this recipe cannot be estimated (no nutrient profiles for its ingredients).")
    # what the product is named after keeps most of its share, so a hazelnut spread stays a hazelnut spread (QA2-6)
    keep = keep_floors(defining_tokens(product, original), original, commodity, ctx)
    problem = ga.Problem(original, ctx, goal=req.goal if commodity or req.goal == "nutriscore" else "nutriscore", commodity=commodity,
                         keep=keep)
    unknown = R.unknown_share(original, ctx)
    if unknown > MAX_UNKNOWN_SHARE:
        raise HTTPException(status_code=422, detail=f"{100 * unknown:.0f}% of this recipe has no nutrient profile (its "
                            "ingredient list is probably garbled), so its nutrition cannot be estimated.")
    # ask for extra candidates and keep only those that differ visibly: no ingredient moves by NEAR_TWIN_PP or more
    # against a proposal already kept (a 0.1 pp difference is the same suggestion to a person)
    found = []
    for candidate in ga.optimize(problem, budget=BUDGET, top_k=3 * req.max_results):
        if all(max(abs(candidate.get(t, 0.0) - other.get(t, 0.0)) for t in set(candidate) | set(other)) * 100 >= NEAR_TWIN_PP
               for other in found):
            found.append(candidate)
    found = found[: req.max_results]
    results = []
    for candidate in found:
        e = ga.evaluate(candidate, problem)
        changed = changes(original, candidate, ctx, texts)
        results.append({
            "recipe": describe(candidate, ctx, texts), "changes": changed,
            "nutri_points": e["points"], "nutri_grade": nutriscore.grade(e["points"]), "points_gained": e["points_gained"],
            "exposure_pct": round(e["exposure"], 1) if commodity else None,
            "exposure_cut_pp": round(e["exposure_cut"], 1) if commodity else None,
            "constraints": e["checks"], "why": why(changed, e["points_gained"], e["exposure_cut"], commodity),
        })
    base_points = problem.base_points
    estimated = nutriscore.grade(base_points) if base_points is not None else None
    official = product["nutriscore"].upper() if product["nutriscore"] else None
    warnings = []
    if estimated and official and abs(ord(estimated) - ord(official)) >= FAR_GRADE_LETTERS:
        warnings.append({"code": "grade_far_from_official", "text": WARNINGS["grade_far_from_official"]})
    return {
        "product": {"code": product["code"], "name": product["name"], "printed_nutriscore": product["nutriscore"]},
        "goal": problem.goal, "commodity": commodity,
        "original": {"recipe": describe(original, ctx, texts), "nutri_points": base_points,
                     "nutri_grade": estimated, "official_grade": official,
                     "exposure_pct": round(problem.base_exposure, 1) if commodity else None,
                     "share_without_nutrient_profile_pct": round(100 * unknown, 1)},
        "reformulations": results,
        "checks": {"grade_is_indicative": True, "functions_kept": True, "plausibility": "ingredient co-occurrence (PMI)", "flavour_checked": False,
                   "bert_checked": False},
        "caveats": CAVEATS, "warnings": warnings,
        "note": None if results else "No reformulation passed every constraint and improved the goal for this product.",
    }
