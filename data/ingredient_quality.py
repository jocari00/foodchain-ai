"""Which parsed "ingredients" are not ingredients at all (QA-33, QA-3).

Open Food Facts parses whatever text sits in the ingredients field: headings ("CREMA AL CACAO ... Ingredientes"),
OCR'd nutrition tables ("VALOR ENERGÉTICO GRASAS"), storage, lot and allergen lines, and paragraphs it could not split.
Those rows get percentage estimates too, so they steal share from the real ingredients, and a heading containing
"cacao" was even counted as cocoa (Nocilla: 54.6% cocoa, commodities summing to 118%).

Shared by data/exposure.py (exposure table) and api/products.py (product page). No pandas here: the API image is slim.
"""

import re

HEADING = r"\b(?:ingredientes?|ingredients?|ingr[eé]dients?|ingredi[eë]nten|zutaten|ingredienti|ingredientai|sk[lł]adniki)\b"
NUTRITION = (r"\bkj\b|\bkcal\b|valor(?:es)? energ|valor(?:es)? medios|informaci[oó]n nutricional|nutrition|\benergy\b|"
             r"de las cuales|of which|\bdont\b|\bl[ií]pid|\bsaturad[ao]s?\b|\bpoli-?insaturad|\bmono-?insaturad|"
             r"hidratos de carbono|energ[eé]tic|\bisento\b|\bpor 100 ?(?:g|ml)\b|\bper 100 ?(?:g|ml)\b|\b(?:por|per) \d+ (?:galletas|bolachas|biscuits)\b")
STORAGE = (r"consumir preferentemente|consumir antes|best before|fecha de caducidad|\bcaducidad\b|\blote?\b|"
           r"cons[eé]rv(?:ar|ese|e)|store in|keep in|guardar en|lugar fresco|cool and dry|una vez abierto|"
           r"puede contener|may contain|peut contenir|kan sporen|trazas de|sugerencia de presentaci|^sin gluten$|^gluten free$")
LEFTOVER = r"^equivalente a\b|^(?:ylo|y/o)\s"   # notes and fragments left by the parser (QA-39)
JUNK = re.compile(f"{HEADING}|{NUTRITION}|{STORAGE}|{LEFTOVER}", re.IGNORECASE)
CONTAINS_PREFIX = re.compile(r"^contiene\s+\d+(?:[.,]\d+)?\s*%\s+de\s+", re.IGNORECASE)


def display_text(text: str | None) -> str | None:
    """The ingredient name without a label prefix: "contiene 4.5% de leche desnatada en polvo" -> "leche desnatada en polvo"."""
    return CONTAINS_PREFIX.sub("", text) if text else text
BLOB_WORDS = 8  # a "single ingredient" longer than this is a paragraph OFF could not split


SHORT_REAL = {"té", "te", "ei", "ou", "uf"}  # real 2-letter ingredients: tea (es/fr), egg (nl), egg (pt)


def is_junk(text: str | None) -> bool:
    """A heading, nutrition-table text, a storage/lot/allergen line, or a 1–2 letter OCR fragment: not food."""
    t = (text or "").strip().lower()
    if len(t) <= 2:
        return t not in SHORT_REAL
    return bool(JUNK.search(t))


def is_blob(text: str | None) -> bool:
    """An unsplit paragraph (more than BLOB_WORDS words) that isn't junk: its content is unknown."""
    return not is_junk(text) and len((text or "").split()) > BLOB_WORDS


LEADING_HEADING = re.compile(r"^\s*(?:ingredientes?|ingredients?|ingr[eé]dients?|zutaten|ingredienti)\s*[:.]?\s+(?=\S)", re.IGNORECASE)
QUALIFIER = re.compile(r"^(?:integral|integrales|refinad[oa]s?|virgen(?: extra)?|extra|desgrasad[oa]|en polvo|"
                       r"alto oleico|natural|ecol[oó]gic[oa]|bio|wholegrain|whole ?meal|refined|virgin|organic)$", re.IGNORECASE)


def strip_leading_heading(text: str | None) -> str | None:
    """ "INGREDIENTES Harina de trigo" -> "Harina de trigo" (QA2-20). A heading elsewhere in the text stays junk."""
    return LEADING_HEADING.sub("", text) if isinstance(text, str) and text else text


def is_qualifier(text: str | None) -> bool:
    """A word split off its ingredient: "harina de trigo integral 30%" parsed as "harina de trigo" + "integral" (QA2-20)."""
    return isinstance(text, str) and bool(QUALIFIER.match(text.strip()))
