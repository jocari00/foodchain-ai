"""Product search (QA-35, QA-36, QA-40) on a tiny fixture Parquet (never the real data)."""

import duckdb
import pytest
from fastapi.testclient import TestClient

from api import config, products
from api.main import app


def tags(cat) -> str:
    """SQL list literal for one tag, several tags, or none."""
    cats = [cat] if isinstance(cat, str) else (cat or [])
    return "[" + ", ".join(repr(c) for c in cats) + "]" if cats else "[]::VARCHAR[]"


def ingredients(first: str) -> str:
    return f'[{{"id": "en:x", "text": "{first}", "percent": null, "percent_estimate": 60.0, "ingredients": null}}]'


@pytest.fixture()
def client(tmp_path, monkeypatch):
    rows = [
        # code, Spanish name, brand, category, first ingredient
        ("3017620420047", "Nutella", "Ferrero", "en:cocoa-and-hazelnuts-spreads", "azúcar"),
        ("02841021", "Azucar", "Azucarera", "en:sugars", "azúcar"),
        ("84100000001", "Azúcar glas", "Hacendado", "en:powdered-sugars", "azúcar"),
        ("84100000002", "Leche", "Lindt", "en:milk-chocolates", "azúcar"),
        ("84100000003", "Leche entera", "Pascual", "en:milks", "leche entera"),
        ("84100000004", "Galletas", "", None, "harina de trigo"),
        ("84100000005", "Galletas Digestive", "Marca", "en:biscuits", "harina de trigo"),
        # last tag in French: the category shown must be the English one, which the taxonomy translates (QA-26)
        ("84100000006", "Crema de cacao", "Marca", ["en:cocoa-and-hazelnuts-spreads", "fr:pates-a-tartiner"], "azúcar"),
        ("84100000007", "LUNGO DECAFFEINATODoux et léger", "Auchan", "en:coffees", "café"),
        ("84100000008", "Galletas con chocolate", "Marca", "en:chocolate-biscuits", "harina de trigo"),
        ("84100000009", "ColaCao", "ColaCao", "en:cocoa-powders", "azúcar"),
        ("84100000010", "Cola zero", "Marca", "en:colas", "agua carbonatada"),
        ("4000539107245", "4000539107245", "Lindt, Lindt & Sprüngli", "en:dark-chocolates", "pasta de cacao"),
        ("84100000011", "Galetas de Navidad", "Marca", "en:biscuits", "harina de trigo"),
        ("7613031513611", "h", "Nesquik, Nestlé", "en:flavoured-milks", "leche"),
    ]
    values = ", ".join(
        f"('{c}', [{{'lang': 'es', 'text': '{n}'}}], '{b}', {tags(cat)}, "
        f"[{{'lang': 'es', 'text': '{i}'}}], '{ingredients(i)}', [], 'c', NULL)"
        for c, n, b, cat, i in rows)
    (tmp_path / "clean").mkdir()
    duckdb.sql(f"""
        COPY (SELECT * FROM (VALUES {values})
              t(code, product_name, brands, categories_tags, ingredients_text, ingredients, nutriments, nutriscore_grade, nova_group))
        TO '{tmp_path}/clean/off_spain.parquet' (FORMAT parquet)
    """)
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    products.reset()
    yield TestClient(app)
    products.reset()


def codes(client, q):
    return [r["code"] for r in client.get("/products/search", params={"q": q}).json()["results"]]


def test_barcode_finds_the_product_directly(client):
    assert codes(client, "3017620420047") == ["3017620420047"]


def test_barcode_ignores_leading_zeros(client):
    assert codes(client, "02841021") == ["02841021"]
    assert codes(client, "0002841021") == ["02841021"]   # same barcode written with extra zeros


def test_short_numbers_are_not_barcodes(client):
    assert codes(client, "1234") == []


def test_accents_and_case_do_not_matter(client):
    with_accent, without, upper = codes(client, "azúcar"), codes(client, "azucar"), codes(client, "AZUCAR")
    assert with_accent == without == upper
    assert set(with_accent) >= {"02841021", "84100000001"}


def test_products_whose_first_ingredient_matches_come_first(client):
    # Both names start with "Leche"; the milk (first ingredient: leche) beats the chocolate bar called "Leche".
    assert codes(client, "leche")[0] == "84100000003"


def test_branded_products_come_before_bare_entries(client):
    # Both start with "Galletas" and share the first ingredient: the one with a brand and a category comes first.
    found = codes(client, "galletas")
    assert found.index("84100000005") < found.index("84100000004")


def test_category_is_the_english_tag_not_the_last_one(client):
    results = client.get("/products/search", params={"q": "crema de cacao"}).json()["results"]
    assert results[0]["code"] == "84100000006"
    assert results[0]["category"] == "Cocoa and hazelnuts spreads"


def test_glued_name_parts_are_split_but_camel_case_brands_are_not(client):
    """QA2-4: OFF glued "DECAFFEINATO" and "Doux"."""
    names = [r["name"] for r in client.get("/products/search", params={"q": "lungo"}).json()["results"]]
    assert names == ["LUNGO DECAFFEINATO Doux et léger"]
    from api import products as p
    con = p.cursor()
    sql = r"""SELECT regexp_replace(regexp_replace($t, '(\p{Lu}{2,})(\p{Lu}\p{Ll}{2,})', '\1 \2', 'g'),
                                     '(\p{Ll}{4,})(\p{Lu}\p{Ll}{3,})', '\1 \2', 'g')"""
    for kept in ["KitKat Chunky", "McVitie's Digestive", "PepsiCo"]:
        assert con.execute(sql, {"t": kept}).fetchone()[0] == kept


def test_words_match_in_any_order(client):
    # QA2-23: "galletas chocolate", "chocolate galletas" and "galletas con chocolate" all find the same biscuit.
    for q in ["galletas chocolate", "chocolate galletas", "galletas con chocolate"]:
        assert codes(client, q)[0] == "84100000008", q


def test_cola_ranks_colas_before_other_names_starting_with_cola(client):
    # QA2-24: both names start with "cola"; the product in the colas category comes first.
    assert codes(client, "cola")[:2] == ["84100000010", "84100000009"]


def test_a_typo_still_finds_the_product(client):
    # QA2-28: "nutela" → Nutella (fuzzy fallback when nothing matches exactly).
    assert codes(client, "nutela")[0] == "3017620420047"
    assert codes(client, "xqzw") == []


def test_a_barcode_typed_as_the_name_falls_back_to_the_brand(client):
    # QA2-25: OFF has a Lindt bar whose name is its barcode.
    r = client.get("/products/search", params={"q": "lindt"}).json()["results"]
    assert {x["code"]: x["name"] for x in r}["4000539107245"] == "Lindt"


@pytest.mark.parametrize("q", ["a(", "[abc", "c++", "**", "a\\", "cola|leche", "a{2"])
def test_regex_characters_in_the_query_do_not_crash(client, q):
    # #143 review: the query goes into a regexp for whole-word ranking; it must be matched literally.
    assert client.get("/products/search", params={"q": q}).status_code == 200


def test_a_few_exact_hits_still_get_the_typo_fallback(client):
    # QA5-7: "galetas" matches one product exactly; the biscuits spelt "galletas" follow it.
    found = codes(client, "galetas")
    assert found[0] == "84100000011" and {"84100000004", "84100000005", "84100000008"} <= set(found)


@pytest.mark.parametrize("q", ["   ", " a ", "\t\t"])
def test_queries_of_spaces_are_rejected_like_one_letter(client, q):
    # QA5-8: min_length=2 used to count the spaces and return arbitrary products.
    assert client.get("/products/search", params={"q": q}).status_code == 422
    assert client.get("/products/search", params={"q": "  nutella  "}).json()["results"][0]["code"] == "3017620420047"


def test_a_one_letter_name_falls_back_to_the_brand(client):
    # QA5-9: OFF names a Nesquik just "h".
    r = client.get("/products/search", params={"q": "nesquik"}).json()["results"]
    assert {x["code"]: x["name"] for x in r}["7613031513611"] == "Nesquik"
