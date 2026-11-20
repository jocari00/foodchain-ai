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
    return result


def copilot_response(result: dict, lang: Lang) -> dict:
    """Product name, and every ingredient {id, name} in the original recipe and in each reformulation's recipe
    and changes. (The generated `why` sentence stays as the optimizer wrote it.)"""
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
    return result
