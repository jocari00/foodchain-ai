"""Junk filter (QA-33, QA-3): real examples from the products the Bug Hunt reported."""

import pandas as pd
import pytest

from exposure import compute_exposure, usable_rows
from ingredient_quality import is_blob, is_junk


@pytest.mark.parametrize("text", [
    "CREMA AL CACAO CON AVELLANAS Ingredientes",       # heading (Nocilla 21223181)
    "Ingrediënten",                                    # Dutch heading (Nocilla Duo)
    "VALOR ENERGÉTIC GRASAS",                          # nutrition table (Hacendado bread)
    "LÍPID de las cuales",
    "saturadas", "poliinsaturadas",
    "Energy Grasas Lipidos Fat 822 kJ Por 5 galletas",
    "Per 5 biscuits",
    "Store in a cool and dry place",
    "Best Before: 13 JUN 26 L25161",
    "Kan sporen van andere NOTEN bevatten",
    "puede contener trazas de soja",
    "d",                                               # OCR fragment
    "equivalente a 36% de leche desnatada reconstituida",   # parser leftovers (QA-39)
    "ylo productos derivados",
])
def test_junk(text):
    assert is_junk(text)


@pytest.mark.parametrize("text", [
    "azúcar", "Harina de trigo", "manteca de cacao", "aceite de girasol alto oleico", "grasa de palma",
    "leche desnatada en polvo", "cacao desgrasado en polvo", "chocolate con leche", "sal", "agua",
    "proteínas de leche", "jarabe de glucosa", "té", "ei",   # real 2-letter ingredients (Pol's review)
])
def test_real_ingredients_are_not_junk(text):
    assert not is_junk(text) and not is_blob(text)


def test_unsplit_paragraph_is_a_blob():
    assert is_blob("aceite de girasolagua huevo y Ismael de huevo vinagre de halcón azúcar")
    assert is_blob("AL CRISTA MÁXIMO SABOR PEPSI 20 25 LISBOA ZERO AÇÚCAR UEFA")


def rows(code, items):
    """items: (idx, parent_idx, text, commodity, percent_estimate, is_in_taxonomy, ingredient_id)."""
    df = pd.DataFrame(items, columns=["idx", "parent_idx", "text_norm", "commodity", "percent_estimate",
                                      "is_in_taxonomy", "ingredient_id"])
    df["code"], df["is_declared"] = code, False
    df["has_children"] = df["idx"].isin(df["parent_idx"].dropna())
    df["parent_idx"] = df["parent_idx"].astype("Int64")
    return df


def exposure(df):
    usable = usable_rows(df)
    if usable.empty:          # every product filtered out (real runs always keep tens of thousands)
        return {}
    out = compute_exposure(usable)
    return {(r.code, r.commodity): r.exposure_pct for r in out.itertuples()}


def test_heading_no_longer_counts_as_cocoa():
    # Nocilla 21223181: the heading holding "azúcar" was linked to cocoa and counted itself (54.6% cocoa, sum 118%)
    df = rows("noc", [
        (0, None, "crema al cacao con avellanas ingredientes", "cocoa", 39.6, False, "es:crema"),
        (1, 0, "azúcar", "sugar", 39.6, True, "en:sugar"),
        (2, None, "aceite de girasol", "sunflower_oil", 23.9, True, "en:sunflower-oil"),
        (3, None, "cacao desgrasado en polvo", "cocoa", 15.0, True, "en:fat-reduced-cocoa-powder"),
        (4, None, "aroma", None, 21.5, True, "en:flavouring"),
    ])
    e = exposure(df)
    assert e[("noc", "cocoa")] == pytest.approx(15.0, abs=0.1)
    assert e[("noc", "sugar")] == pytest.approx(39.6, abs=0.1)
    assert sum(v for (c, _), v in e.items() if c == "noc") <= 100


def test_nutrition_table_rows_are_removed_and_shares_recomputed():
    # junk below 40% of the estimates: dropped, the real ingredients recomputed to the whole product
    df = rows("bread", [
        (0, None, "valor energético grasas", None, 20.0, False, "es:x"),
        (1, None, "harina de trigo", "wheat", 48.0, True, "en:wheat-flour"),
        (2, None, "agua", None, 24.0, True, "en:water"),
        (3, None, "levadura", None, 8.0, True, "en:yeast"),
    ])
    assert exposure(df)[("bread", "wheat")] == pytest.approx(60.0, abs=0.5)


def test_junk_that_took_most_of_the_estimates_hides_the_exposure():
    # QA2-19 / Hacendado bread 8402001000560: OCR'd nutrition rows took 87% of OFF's estimates, so the estimates of
    # the real rows are distorted too (wheat 6.9%): show nothing rather than a false number
    df = rows("bread", [
        (0, None, "valor energétic grasas", None, 49.3, False, "es:x"),
        (1, None, "lípid de las cuales", None, 24.0, False, "es:y"),
        (2, None, "d", None, 13.9, False, "es:d"),
        (3, None, "harina de trigo", "wheat", 6.9, True, "en:wheat-flour"),
        (4, None, "agua", None, 3.5, True, "en:water"),
        (5, None, "levadura", None, 1.7, True, "en:yeast"),
        (6, None, "azúcar", "sugar", 0.9, True, "en:sugar"),
    ])
    assert exposure(df) == {}


def test_product_made_of_one_blob_gets_no_exposure():
    df = rows("pepsi", [(0, None, "al crista máximo sabor pepsi 20 25 lisboa zero açúcar uefa", "sugar", 100.0, False, "en:al")])
    assert exposure(df) == {}


def test_single_ingredient_packs_keep_100_but_chocolate_and_negations_do_not():
    kitkat = rows("kitkat", [(0, None, "chocolates", "cocoa", 100.0, True, "en:chocolate")])
    sugar = rows("pack", [(0, None, "azúcar", "sugar", 100.0, True, "en:sugar")])
    coffee = rows("cafe", [(0, None, "café molido de tueste natural", "coffee", 100.0, False, "es:cafe-molido")])
    cola = rows("cola", [(0, None, "cola zero azúcares açúcares", "sugar", 100.0, False, "en:cola-zero")])
    e = exposure(pd.concat([kitkat, sugar, coffee, cola], ignore_index=True))
    assert e == {("pack", "sugar"): 100.0, ("cafe", "coffee"): 100.0}


def test_azucer_typo_links_to_sugar_but_starch_sugars_do_not():
    # QA-38: "azucer" is a source typo for azúcar; glucose syrup / dextrose come from starch, not cane/beet
    from commodity_rules import link
    assert link("azucer") == "sugar"
    assert link("jarabe de glucosa") is None and link("dextrosa") is None and link("Glukosesirup") is None


def test_full_exposure_needs_a_pure_category_or_name():
    """QA2-1: 100% is believable for spaghetti or a sugar bag, not for a candy or a jam with an incomplete list."""
    from exposure import implausible_full
    exp = pd.DataFrame({"code": ["pasta", "bag", "candy", "jam", "cafe", "bar100", "nesq"],
                        "commodity": ["wheat", "sugar", "sugar", "sugar", "coffee", "cocoa", "cocoa"],
                        "exposure_pct": [100.0, 100.0, 100.0, 100.0, 100.0, 100.0, 100.0]})
    cats = pd.DataFrame({"code": ["pasta", "bag", "candy", "jam", "cafe", "bar100", "nesq"],
                         "categories_tags": [["en:durum-wheat-spaghetti"], ["en:white-sugars"], ["en:candies"], None, [], ["en:dark-chocolates"], []],
                         "name": ["Spaghetti", "Azúcar", "Spaghetti zing strawberry", "mermelada de calabaza", "Café en grano",
                                  "Chocolate negro 100%", "Nesquik puro 100% cacao"]})
    bad = implausible_full(exp, cats)
    assert dict(zip(exp["code"], bad)) == {"pasta": False, "bag": False, "candy": True, "jam": True, "cafe": False,
                                           "bar100": False, "nesq": False}


def test_partial_exposure_is_never_flagged():
    from exposure import implausible_full
    exp = pd.DataFrame({"code": ["x"], "commodity": ["sugar"], "exposure_pct": [55.0]})
    assert not implausible_full(exp, pd.DataFrame({"code": ["x"], "categories_tags": [[]], "name": ["Mermelada"]})).any()
def test_caramel_colour_is_not_sugar():
    # QA2-22: "sugar color IV" (E150d) on Coca-Cola plus Coffee was linked to sugar
    from commodity_rules import link
    assert link("sugar color IV") is None and link("caramel color") is None
    assert link("azúcar caramelizado") == "sugar" and link("azúcar") == "sugar"


def test_whole_pack_text_dump_gets_no_exposure():
    # QA2-19: Lidl "María" has ~186 rows (FI/SV/DK/PT…): the composition is unknown
    items = [(i, None, f"palabra {i}", None, 0.5, True, "en:x") for i in range(160)] + [(160, None, "harina de trigo", "wheat", 20.0, True, "en:wheat-flour")]
    assert exposure(rows("dump", items)) == {}


def test_leading_heading_is_stripped_but_a_trailing_one_stays_junk():
    from ingredient_quality import strip_leading_heading
    # QA2-20 "Maria hojaldrada": the heading was glued to the first (and biggest) ingredient
    assert strip_leading_heading("INGREDIENTES Harina de trigo 69%") == "Harina de trigo 69%"
    assert strip_leading_heading("Ingredientes: azúcar") == "azúcar"
    # Nocilla's heading ends in "Ingredientes": not a prefix, so it stays junk (else it would count as cocoa)
    assert strip_leading_heading("crema al cacao con avellanas ingredientes") == "crema al cacao con avellanas ingredientes"
    assert is_junk("crema al cacao con avellanas ingredientes")


def test_split_qualifier_goes_back_to_its_ingredient():
    # QA2-20 "Pan integral 51%": "harina de trigo integral 30%" parsed as "harina de trigo" + "integral 30%"
    df = rows("pan", [
        (0, None, "agua", None, 35.0, True, "en:water"),
        (1, None, "harina de trigo", "wheat", 32.5, True, "en:wheat-flour"),
        (2, None, "integral", None, 30.0, False, "es:integral"),
        (3, None, "levadura", None, 2.5, True, "en:yeast"),
    ])
    assert exposure(df)[("pan", "wheat")] == pytest.approx(62.5, abs=0.5)
