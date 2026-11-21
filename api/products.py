"""Product search and detail over the Open Food Facts Spain subset.

Reads ${DATA_DIR}/clean/off_spain.parquet (built by data/off_spain.py). On first use, the products
that have an ingredient list are loaded into an in-memory DuckDB table, so requests don't rescan
the file. These functions are also the agent's `search_products` tool.
"""

import json
import threading

import duckdb

from data.ingredient_quality import display_text, is_junk

from api import config

# Nutrients shown on the product page (OFF names, per 100 g).
NUTRIENTS = ["energy-kcal", "fat", "saturated-fat", "carbohydrates", "sugars", "fiber", "proteins", "salt"]

GRADES = {"a", "b", "c", "d", "e"}  # OFF also uses "unknown" / "not-applicable": shown as None

_con = None
_lock = threading.Lock()


class DataNotAvailable(Exception):
    """The Spain subset has not been built (run data/off_spain.py) or DATA_DIR is wrong."""


def products_path() -> str:
    # Plain string join (not pathlib) so s3:// paths keep working.
    return f"{config.DATA_DIR.rstrip('/')}/clean/off_spain.parquet"


def exposure_path() -> str:
    return f"{config.DATA_DIR.rstrip('/')}/features/exposure.parquet"


def _load(path: str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    if path.startswith("s3://"):
        con.sql("INSTALL httpfs; LOAD httpfs; CREATE SECRET (TYPE s3, PROVIDER credential_chain)")
    # Category tags that have a real (not fallback) name in both languages (clean/taxonomy_names.parquet). Optional.
    taxonomy = f"{config.DATA_DIR.rstrip('/')}/clean/taxonomy_names.parquet"
    try:
        con.sql(f"""CREATE TABLE tl AS SELECT coalesce(list(id), []::VARCHAR[]) AS ids FROM (
            SELECT id FROM read_parquet('{taxonomy}') WHERE kind = 'category' AND lang = 'en' AND NOT is_fallback
            INTERSECT SELECT id FROM read_parquet('{taxonomy}') WHERE kind = 'category' AND lang = 'es' AND NOT is_fallback)""")
    except duckdb.IOException:
        con.sql("CREATE TABLE tl AS SELECT []::VARCHAR[] AS ids")
    # Spanish names of category tags, for search ranking (QA2-3). Optional, like `tl`.
    try:
        con.sql(f"""CREATE TABLE cat_es AS SELECT id, name FROM read_parquet('{taxonomy}')
            WHERE kind = 'category' AND lang = 'es'""")
    except duckdb.IOException:
        con.sql("CREATE TABLE cat_es (id VARCHAR, name VARCHAR)")
    # OFF sometimes glues two name parts together (QA2-4): "LUNGO DECAFFEINATODoux et léger", "équilibréCapsules".
    # Split an all-caps run followed by a capitalised word, and a long lower-case word followed by a long capitalised
    # word; short camel case (KitKat, McVitie's, PepsiCo) is left alone.
    unglue = r"""regexp_replace(regexp_replace({t}, '(\p{{Lu}}{{2,}})(\p{{Lu}}\p{{Ll}}{{2,}})', '\1 \2', 'g'),
                                '(\p{{Ll}}{{4,}})(\p{{Lu}}\p{{Ll}}{{3,}})', '\1 \2', 'g')"""
    names_fixed = "list_transform(product_name, x -> {'lang': x.lang, 'text': " + unglue.format(t="x.text") + "})"
    # Prefer the Spanish name, then the main one.
    name = unglue.format(t="""coalesce(
        list_filter(product_name, x -> x.lang = 'es')[1].text,
        list_filter(product_name, x -> x.lang = 'main')[1].text,
        product_name[1].text)""")
    con.sql(f"""
        CREATE TABLE products AS
        SELECT
            code,
            {name} AS name,
            {names_fixed} AS names,               -- every language, for ?lang= (api/i18n.py)
            ingredients_text AS ingredients_texts,
            brands,
            categories_tags,
            -- the most specific tag with a real name in English AND Spanish, then the last en: tag, then the last tag:
            -- the last tag is often es:/fr:/pt: or an untranslated en: phrase (QA-26)
            coalesce(list_filter(categories_tags, x -> list_contains(tl.ids, x))[-1],
                     list_filter(categories_tags, x -> starts_with(x, 'en:'))[-1], categories_tags[-1]) AS category,
            nutriscore_grade,
            nova_group,
            coalesce(
                list_filter(ingredients_text, x -> x.lang = 'es')[1].text,
                list_filter(ingredients_text, x -> x.lang = 'main')[1].text) AS ingredients_text,
            ingredients,
            nutriments
        FROM read_parquet('{path}'), tl
        WHERE ingredients IS NOT NULL AND ingredients <> '[]'
    """)
    # Commodity exposure per product (data/exposure.py), used by scenarios. Optional: empty if not built yet.
    try:
        con.sql(f"CREATE TABLE exposure AS SELECT * FROM read_parquet('{exposure_path()}')")
    except duckdb.IOException:
        con.sql("CREATE TABLE exposure (code VARCHAR, commodity VARCHAR, exposure_pct DOUBLE, "
                "declared_share DOUBLE, n_ingredients BIGINT)")
    return con


def cursor() -> duckdb.DuckDBPyConnection:
    """Public alias: other API modules (scenarios) query the same in-memory tables."""
    return _cursor()


def _cursor() -> duckdb.DuckDBPyConnection:
    """A cursor on the shared in-memory table (one per request: DuckDB connections aren't thread-safe)."""
    global _con
    with _lock:
        if _con is None:
            try:
                _con = _load(products_path())
            except duckdb.IOException as e:
                raise DataNotAvailable(f"Cannot read {products_path()}: run data/off_spain.py first") from e
        return _con.cursor()


def reset():
    """Forget the loaded table (tests, or after the data is rebuilt)."""
    global _con
    with _lock:
        _con = None


def _normalise(text: str) -> str:
    """Lower case without accents, like DuckDB's strip_accents(lower(...)): "Azúcar" -> "azucar"."""
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")


def search_products(q: str, limit: int = 20) -> list[dict]:
    """Products matching `q`, ignoring case and accents ("azucar" finds "Azúcar"), on the name in any language or the brand.

    A barcode (8 to 14 digits) finds that product directly, ignoring leading zeros (QA-35).
    Ranking (QA-40): names that start with `q`, then products whose first ingredient is `q` (milks before "Leche"
    chocolates), then products with a brand and a category (before bare, unlabelled entries), then shorter names.
    """
    q = q.strip()
    n = _normalise(q)
    if q.isdigit() and 8 <= len(q) <= 14:
        where = "ltrim(code, '0') = ltrim($n, '0')"
    else:
        where = """strip_accents(lower(products.name)) LIKE '%' || $n || '%'
           OR strip_accents(lower(coalesce(brands, ''))) LIKE '%' || $n || '%'
           OR len(list_filter(names, x -> strip_accents(lower(x.text)) LIKE '%' || $n || '%')) > 0"""
    rows = _cursor().execute(
        f"""
        SELECT code, products.name, brands, category, nutriscore_grade
        FROM products LEFT JOIN cat_es c ON c.id = products.category
        WHERE {where}
        ORDER BY
            strip_accents(lower(coalesce(products.name, ''))) LIKE $n || '%' DESC,
            strip_accents(lower(coalesce(c.name, ''))) LIKE '%' || $n || '%' DESC,   -- "Galletas" biscuits before a salami named "Galletas" (QA2-3)
            strip_accents(lower(coalesce(json_extract_string(ingredients, '$[0].text'), ''))) LIKE $n || '%' DESC,
            (coalesce(brands, '') <> '' AND category IS NOT NULL) DESC,
            length(products.name), code
        LIMIT $limit
        """,
        {"n": n, "limit": limit},
    ).fetchall()
    return [
        {"code": code, "name": name, "brands": brands, "category": category, "nutriscore": _grade(nutriscore)}
        for code, name, brands, category, nutriscore in rows
    ]


def _grade(nutriscore: str | None) -> str | None:
    return nutriscore if nutriscore in GRADES else None


def _ingredient(item: dict) -> dict:
    """One ingredient for the API: label text, OFF id, estimated % of the product, declared % if any."""
    return {
        "text": item.get("text"),
        "id": item.get("id"),
        "percent_estimate": item.get("percent_estimate"),
        "percent_declared": item.get("percent"),
        "ingredients": [_ingredient(i) for i in item.get("ingredients") or []],
    }


def _drop_junk(items: list[dict]) -> tuple[list[dict], int]:
    """Remove headings, nutrition-table text and storage lines (QA-33); a junk heading's sub-ingredients move up.
    Returns (cleaned list, number of rows removed)."""
    out, removed, seen = [], 0, set()
    for item in items:
        key = (item.get("id") or "", (item.get("text") or "").strip().lower())
        if item.get("id") and key[0] in {k[0] for k in seen} and not item.get("ingredients"):
            removed += 1          # the same ingredient listed twice (a second language copy, QA2-22: E338 E952…)
            continue
        seen.add(key)
        children, n = _drop_junk(item.get("ingredients") or [])
        removed += n
        if is_junk(item.get("text")):
            out.extend(children)
            removed += 1
        else:
            out.append({**item, "text": display_text(item.get("text")), "ingredients": children or None})
    return out, removed


def _rescale(items: list[dict], factor: float) -> list[dict]:
    return [{**i, "percent_estimate": None if i.get("percent_estimate") is None else max(i["percent_estimate"], 0) * factor,
             "ingredients": _rescale(i.get("ingredients") or [], factor) or None} for i in items]


def clean_ingredients(items: list[dict]) -> list[dict]:
    """The real ingredients only; when junk took a share, the estimates are rescaled to sum to 100 again."""
    cleaned, removed = _drop_junk(items)
    total = _leaf_total(cleaned)
    if total <= 0:
        return cleaned
    if removed:  # junk took a share: the real ingredients make up the whole product
        return _rescale(cleaned, 100 / total)
    # Rounding drift only (OFF's leaves sum to 99.4% for Nutella): normalise like the exposure table, so sugar reads
    # 51.5% here and in the commodity bars (QA2-16). A bigger gap means sub-ingredients are listed only in part
    # ("chocolate 20% (cocoa paste 70%)"): leave OFF's figures alone.
    return _rescale(cleaned, 100 / total) if 95 <= total <= 105 and abs(total - 100) > 0.05 else cleaned


def _leaf_total(items: list[dict]) -> float:
    return sum(_leaf_total(i["ingredients"]) if i.get("ingredients") else max(i.get("percent_estimate") or 0, 0)
               for i in items)


def get_product(code: str) -> dict | None:
    row = _cursor().execute(
        """
        SELECT code, name, brands, categories_tags, nutriscore_grade, nova_group,
               ingredients_text, ingredients, nutriments
        FROM products WHERE code = $code
        """,
        {"code": code},
    ).fetchone()
    if row is None:
        return None
    code, name, brands, categories, nutriscore, nova, ingredients_text, ingredients, nutriments = row
    # Stored as float32: round away the noise (0.10000000149 -> 0.1).
    nutrition = {
        n["name"]: round(n["100g"], 3) for n in nutriments or [] if n["name"] in NUTRIENTS and n["100g"] is not None
    }
    return {
        "code": code,
        "name": name,
        "brands": brands,
        "categories": categories or [],
        "nutriscore": _grade(nutriscore),
        "nova_group": nova,
        "ingredients_text": ingredients_text,
        "ingredients": [_ingredient(i) for i in clean_ingredients(json.loads(ingredients))],
        "nutrition_100g": nutrition,
    }
