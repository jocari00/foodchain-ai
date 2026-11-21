"""English / Spanish display strings for API responses (#81). English is the default; brands are never translated.

Endpoints build their response as before (raw OFF tags and ids, so internal code and the agent's tools are
unchanged) and call one of the `*_response(..., lang)` functions here just before returning it. Only display
strings change; the response shape stays the same, so the web only has to pass `?lang=`.

- ingredient name  = OFF taxonomy name of its id in `lang` (clean/taxonomy_names.parquet, data/off_taxonomy.py);
                     unknown id → the label text with OFF's `_allergen_` underscores removed
- category label   = taxonomy name of the tag in `lang`; unknown tag → the tag without its language prefix
- product name     = OFF product_name in `lang`, else Spanish, else OFF's main name (brands untouched)
- commodity names and retail-index labels = `name` / `name_es`, `label` / `label_es` in commodities.yaml
"""

import re
import threading
from typing import Literal

import duckdb

from api import config, products, scenario

Lang = Literal["en", "es"]
LANGS = ("en", "es")
_names: dict[tuple[str, str, str], str] | None = None
_lock = threading.Lock()


def taxonomy_path() -> str:
    return f"{config.DATA_DIR.rstrip('/')}/clean/taxonomy_names.parquet"


def names() -> dict[tuple[str, str, str], str]:
    """{(kind, id, lang): name}. Empty if the table hasn't been built: every lookup then falls back to cleaning."""
    global _names
    if _names is None:
        with _lock:
            if _names is None:
                con = duckdb.connect()
                path = taxonomy_path()
                if path.startswith("s3://"):
                    con.sql("INSTALL httpfs; LOAD httpfs; CREATE SECRET (TYPE s3, PROVIDER credential_chain)")
                try:
                    rows = con.sql(f"SELECT kind, id, lang, name FROM read_parquet('{path}')").fetchall()
                except duckdb.Error:
                    rows = []
                _names = {(k, i, lang): n for k, i, lang, n in rows}
    return _names


def reset():
    global _names
    with _lock:
        _names = None


def clean_text(text: str | None) -> str | None:
    """'_avellanas_ tostadas' → 'avellanas tostadas' (OFF marks allergens with underscores)."""
    if text is None:
        return None
    return re.sub(r"\s+", " ", text.replace("_", " ")).strip(" ,.;:")


def ingredient_name(ingredient_id: str | None, text: str | None, lang: Lang) -> str | None:
    found = names().get(("ingredient", ingredient_id, lang)) if ingredient_id else None
    return _lower_first(found) if found else clean_text(text)


def _lower_first(name: str) -> str:
    """OFF capitalises some taxonomy names ('Sal', 'Cacao procesado'): lower-case them like the rest ('azúcar'),
    but keep codes and acronyms ('E407', 'UHT')."""
    return name[0].lower() + name[1:] if len(name) > 1 and name[0].isupper() and name[1].islower() else name


def category_name(tag: str | None, lang: Lang) -> str | None:
    if not tag:
        return tag
    found = names().get(("category", tag, lang))
    if found:
        return found
    label = re.sub(r"^[a-z]{2}:", "", tag).replace("-", " ").strip()  # 'fr:Chocolate snack' → 'Chocolate snack'
    return label[:1].upper() + label[1:]


def pick(texts: list[dict] | None, lang: Lang) -> str | None:
    """From OFF's [{lang, text}] list: `lang`, else Spanish, else the main one, else the first."""
    texts = [t for t in texts or [] if t.get("text")]
    for wanted in (lang, "es", "main"):
        for t in texts:
            if t.get("lang") == wanted:
                return t["text"]
    return texts[0]["text"] if texts else None


def product_names(codes: list[str], lang: Lang) -> dict[str, str]:
    """{code: product name in `lang`} for the given barcodes (one query)."""
    if not codes:
        return {}
    rows = products.cursor().execute(
        "SELECT code, names FROM products WHERE code IN (SELECT unnest($codes))", {"codes": list(codes)}).fetchall()
    return {code: pick(texts, lang) for code, texts in rows if pick(texts, lang)}


def commodity_name(commodity: str, lang: Lang) -> str:
    info = scenario.taxonomy().get(commodity, {})
    return (info.get("name_es") if lang == "es" else None) or info.get("name") or commodity


def retail_label(commodity: str, lang: Lang, default: str | None = None) -> str | None:
    hicp = scenario.taxonomy().get(commodity, {}).get("prices", {}).get("hicp", {})
    return (hicp.get("label_es") if lang == "es" else None) or hicp.get("label") or default


# --- one function per response ---------------------------------------------------------------------------------

def _product_rows(rows: list[dict], lang: Lang, category_key: str = "category"):
    """Product lists (search, scenario, substitutes): name in `lang`, category label in `lang`."""
    translated = product_names([r["code"] for r in rows if r.get("code")], lang)
    for r in rows:
        if r.get("code") in translated:
            r["name"] = translated[r["code"]]
        if category_key in r:
            r[category_key] = category_name(r[category_key], lang)
    return rows


def _ingredient_tree(items: list[dict], lang: Lang) -> list[dict]:
    for item in items:
        item["text"] = ingredient_name(item.get("id"), item.get("text"), lang)
        _ingredient_tree(item.get("ingredients") or [], lang)
    return items


def search_response(result: dict, lang: Lang) -> dict:
    _product_rows(result["results"], lang)
    return result


def product_response(product: dict, lang: Lang) -> dict:
    row = products.cursor().execute("SELECT names, ingredients_texts FROM products WHERE code = $code",
                                    {"code": product["code"]}).fetchone()
    if row:
        product["name"] = pick(row[0], lang) or product["name"]
        product["ingredients_text"] = clean_text(pick(row[1], lang) or product["ingredients_text"])
    product["categories"] = [category_name(t, lang) for t in product.get("categories") or []]
    _ingredient_tree(product.get("ingredients") or [], lang)
    return product


def substitutes_response(result: dict, lang: Lang) -> dict:
    result["category"] = category_name(result.get("category"), lang)
    _product_rows(result.get("substitutes") or [], lang)
    result["note"] = note_text(result.get("note"), lang, result.get("commodity"))
    return result


def exposure_response(result: dict, lang: Lang) -> dict:
    for c in result.get("commodities") or []:
        c["name"] = commodity_name(c["commodity"], lang)
    return result


def scenario_response(result: dict, lang: Lang) -> dict:
    result["name"] = commodity_name(result["commodity"], lang)
    if isinstance(result.get("category"), dict) and "label" in result["category"]:
        result["category"]["label"] = retail_label(result["commodity"], lang, result["category"]["label"])
    _product_rows(result.get("products") or [], lang)
    result["note"] = note_text(result.get("note"), lang, result.get("commodity"))
    return result


def radar_response(result: dict, lang: Lang) -> dict:
    for c in result.get("commodities") or []:
        commodity = c.get("commodity") or c.get("id")
        if not commodity:
            continue
        if "name" in c:
            c["name"] = commodity_name(commodity, lang)
        for key in ("retail", "retail_index", "category"):
            if isinstance(c.get(key), dict) and "label" in c[key]:
                c[key]["label"] = retail_label(commodity, lang, c[key]["label"])
        if "label" in c:
            c["label"] = retail_label(commodity, lang, c["label"])
        for country in c.get("supply_risk") or []:
            country["name"] = country_name(country["name"], lang)
    return result


def copilot_response(result: dict, lang: Lang) -> dict:
    """Product name, and every ingredient {id, name} in the original recipe and in each reformulation's recipe
    and changes; the `why` sentence is rebuilt from those localized names in both languages."""
    code = (result.get("product") or {}).get("code")
    if code:
        translated = product_names([code], lang)
        if code in translated:
            result["product"]["name"] = translated[code]
    lists = [(result.get("original") or {}).get("recipe") or []]
    for r in result.get("reformulations") or []:
        lists += [r.get("recipe") or [], r.get("changes") or []]
    for items in lists:
        for item in items:
            item["name"] = ingredient_name(item.get("id"), item.get("name"), lang)
    for r in result.get("reformulations") or []:  # in both languages, from the names localized just above (QA-53)
        if "why" in r:
            r["why"] = why_text(r, result.get("commodity"), lang)
    if lang == "es":
        result["caveats"] = [CAVEATS_ES.get(c, c) for c in result.get("caveats") or []]
        for warning in result.get("warnings") or []:
            warning["text"] = WARNINGS_ES.get(warning.get("code"), warning["text"])
        result["note"] = note_text(result.get("note"), lang)
    return result


# --- generated sentences (#83 part 2): fixed Spanish templates, no machine translation -------------------------
# English sentences we don't recognise stay in English rather than being half-translated.

NOTES_ES = {
    # api/scenario.py METHOD_NOTE
    "Pass-through is estimated per retail category (Eurostat index for Spain) and scaled by each product's commodity "
    "exposure relative to the category's typical exposure. It is an estimate, not a forecast of a specific product's "
    "price.":
        "El traslado al precio se estima por categoría de venta (índice de Eurostat para España) y se escala según la "
        "exposición de cada producto a la materia prima respecto a la exposición típica de la categoría. Es una "
        "estimación, no una previsión del precio de un producto concreto.",
    # models/substitutes/finder.py
    "This product has too little nutrition data to find similar products.":
        "Este producto tiene muy pocos datos nutricionales para buscar productos similares.",
    "Not enough similar products in its categories to suggest alternatives.":
        "No hay suficientes productos similares en sus categorías para sugerir alternativas.",
    "No clearly less-exposed product in this category.":
        "No hay ningún producto claramente menos expuesto en esta categoría.",
    # api/copilot.py
    "No reformulation passed every constraint and improved the goal for this product.":
        "Ninguna reformulación cumplió todas las restricciones y mejoró el objetivo para este producto.",
    # api/radar.py
    "No backtest for this commodity yet.": "Todavía no hay backtest para esta materia prima.",
}

WARNINGS_ES = {
    "grade_far_from_official": "La nota estimada para la receta original está dos o más letras lejos de la que figura en el "
                               "producto, así que su lista de ingredientes o la estimación nutricional no es fiable: toma "
                               "estas propuestas con cautela.",
}

CAVEATS_ES = {
    "Nutrition is estimated from per-ingredient profiles learned on Open Food Facts, not measured. On held-out products "
    "the grade computed from the estimated nutrients equals the grade from the real nutrients only 45% of the time, so "
    "read the Nutri-Score change as a direction and a relative gain, not as a new letter grade.":
        "La nutrición se estima a partir de perfiles por ingrediente aprendidos en Open Food Facts; no está medida. En "
        "productos de prueba, la nota calculada con los nutrientes estimados coincide con la de los nutrientes reales "
        "solo el 45% de las veces: lee el cambio de Nutri-Score como una dirección y una mejora relativa, no como una "
        "nueva letra.",
    "Flavour similarity (C8) and the Ingredient BERT plausibility (C7) are not checked in v0; plausibility is how often "
    "the ingredients appear together in OFF products.":
        "La similitud de sabor (C8) y la plausibilidad de Ingredient BERT (C7) no se comprueban en la v0; la "
        "plausibilidad es la frecuencia con la que los ingredientes aparecen juntos en productos de OFF.",
    "Swaps come from a small hand-written table. A proposal is a suggestion to test, not a validated recipe.":
        "Los cambios salen de una pequeña tabla escrita a mano. Una propuesta es una sugerencia para probar, no una "
        "receta validada.",
}

COUNTRIES_ES = {"Côte d'Ivoire": "Costa de Marfil", "Ghana": "Ghana", "Ecuador": "Ecuador", "Cameroon": "Camerún",
                "Nigeria": "Nigeria", "Indonesia": "Indonesia", "Brazil": "Brasil", "Colombia": "Colombia"}


def note_text(note: str | None, lang: Lang, commodity: str | None = None) -> str | None:
    """A generated note in `lang`. Notes that name a commodity are rebuilt from it; unknown notes stay English."""
    if note is None or lang == "en":
        return note
    if note in NOTES_ES:
        return NOTES_ES[note]
    if commodity and note.startswith("No reliable pass-through model for "):
        return (f"Todavía no hay un modelo fiable de traslado al precio para {commodity_name(commodity, 'es').lower()} "
                "(no supera a referencias simples con datos de 2024–2026), así que solo se muestra la exposición.")
    if commodity and note.startswith("This product contains no "):
        return f"No detectamos {commodity_name(commodity, 'es').lower()} en este producto."
    return note


def copilot_error(detail: str, lang: Lang) -> str:
    """The Copilot's 404/422 explanations in `lang` (QA-54). Unknown sentences stay as they are."""
    if lang == "en":
        return detail
    if detail.startswith("No product with code "):
        return f"No hay ningún producto con el código {detail.removeprefix('No product with code ')}"
    if detail.startswith("This product has fewer than 2 ingredients"):
        return "Este producto tiene menos de 2 ingredientes con una proporción estimada."
    if detail.startswith("No commodity makes up 5%"):
        return "Ninguna materia prima supone el 5% o más de esta receta: no hay nada que reducir."
    if detail.startswith("The nutrition of this recipe cannot be estimated"):
        return "No se puede estimar la nutrición de esta receta (sus ingredientes no tienen perfil nutricional)."
    garbled = re.match(r"(\d+)% of this recipe has no nutrient profile", detail)
    if garbled:
        return (f"El {garbled.group(1)}% de esta receta no tiene perfil nutricional (su lista de ingredientes probablemente "
                "está mal leída), así que no se puede estimar su nutrición.")
    return detail


def why_text(reformulation: dict, commodity: str | None, lang: Lang) -> str:
    """The Copilot's one-line explanation, rebuilt from the proposal's own fields (same logic as copilot.why), in
    `lang`, using the ingredient names already localized in `changes` (so an English page never says "Harina de trigo")."""
    changed = reformulation.get("changes") or []
    if lang == "en":
        down = sorted((c for c in changed if c["to_pct"] < c["from_pct"]), key=lambda c: c["to_pct"] - c["from_pct"])  # biggest drop first
        up = sorted((c for c in changed if c["to_pct"] > c["from_pct"]), key=lambda c: c["from_pct"] - c["to_pct"])  # biggest rise first (QA3: the sentence named the smallest)
        parts = []
        if down and up:
            parts.append(f"Moves {down[0]['from_pct'] - down[0]['to_pct']:.0f} points from {down[0]['name']} to {up[0]['name']}")
        effects = []
        gained = reformulation.get("points_gained") or 0
        if gained:
            effects.append(f"{abs(gained)} Nutri-Score point{'s' if abs(gained) != 1 else ''} {'better' if gained > 0 else 'worse'}")
        cut = reformulation.get("exposure_cut_pp") or 0
        if commodity and cut:
            effects.append(f"{abs(cut):.0f} pp {'less' if cut > 0 else 'more'} {commodity_name(commodity, 'en').lower()}")
        sentence = ". ".join(parts + ([", ".join(effects)] if effects else []))
        return (sentence[:1].upper() + sentence[1:] + ". " if sentence else "") + "Every original function is still covered."
    down = sorted((c for c in changed if c["to_pct"] < c["from_pct"]), key=lambda c: c["to_pct"] - c["from_pct"])  # biggest drop first
    up = sorted((c for c in changed if c["to_pct"] > c["from_pct"]), key=lambda c: c["from_pct"] - c["to_pct"])  # biggest rise first (QA3: the sentence named the smallest)
    parts = []
    if down and up:
        parts.append(f"Pasa {down[0]['from_pct'] - down[0]['to_pct']:.0f} puntos de {down[0]['name']} a {up[0]['name']}")
    effects = []
    gained = reformulation.get("points_gained") or 0
    if gained:
        effects.append(f"{abs(gained)} punto{'s' if abs(gained) != 1 else ''} de Nutri-Score "
                       f"{'mejor' if gained > 0 else 'peor'}")
    cut = reformulation.get("exposure_cut_pp") or 0
    if commodity and cut:
        effects.append(f"{abs(cut):.0f} pp {'menos' if cut > 0 else 'más'} de {commodity_name(commodity, 'es').lower()}")
    sentence = ". ".join(parts + ([", ".join(effects)] if effects else []))
    return (sentence[:1].upper() + sentence[1:] + ". " if sentence else "") + \
        "Todas las funciones originales siguen cubiertas."


def country_name(name: str, lang: Lang) -> str:
    return COUNTRIES_ES.get(name, name) if lang == "es" else name


def risk_response(result: dict, lang: Lang) -> dict:
    for c in result.get("countries") or []:
        c["name"] = country_name(c["name"], lang)
    return result
