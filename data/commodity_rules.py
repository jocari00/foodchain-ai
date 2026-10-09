"""Keyword-baseline linker: ingredient (text + OFF id) → commodity, from data/taxonomy/commodities.yaml.

This is the baseline the ingredient linker (C1) must beat. Rules per commodity (`match` in the YAML):
an ingredient matches if its text or OFF id matches an include pattern, and neither matches an exclude
pattern. If several commodities match, the first in the YAML wins.
"""

import re
from functools import lru_cache
from pathlib import Path

import yaml

TAXONOMY = Path(__file__).resolve().parent / "taxonomy" / "commodities.yaml"


@lru_cache(maxsize=1)
def _rules() -> list[tuple[str, re.Pattern, re.Pattern, re.Pattern]]:
    commodities = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))["commodities"]

    def any_of(patterns):
        return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)

    return [
        (c["id"], any_of(c["match"]["text"]), any_of(c["match"]["id"]), any_of(c["match"]["exclude"]))
        for c in commodities
    ]


def commodity_ids() -> list[str]:
    return [cid for cid, *_ in _rules()]


def link(text: str | None, ingredient_id: str | None = None) -> str | None:
    """Commodity id for one ingredient, or None. E.g. link("manteca de cacao") -> "cocoa"."""
    # Missing values may arrive as None or NaN (pandas): treat anything that isn't a string as empty.
    text = text.replace("_", " ").strip() if isinstance(text, str) else ""
    ingredient_id = ingredient_id if isinstance(ingredient_id, str) else ""
    for cid, text_re, id_re, exclude_re in _rules():
        if not (text_re.search(text) or id_re.search(ingredient_id)):
            continue
        if exclude_re.search(text) or exclude_re.search(ingredient_id):
            continue
        return cid
    return None
