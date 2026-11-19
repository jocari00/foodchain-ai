"""Keyword baseline for the function classifier (C6): ingredient text -> set of functions, from data/taxonomy/functions.yaml.

Two sources, both from the YAML (so the YAML stays the single source of truth, as for the commodity linker):
- E-number ranges: "e322", "lecitina (E-322)" -> the function of its range (the same table the labelling sheet used
  for its `suggested` column);
- the examples of each function, matched as whole words: an example "harina de trigo" fires on "harina de trigo integral".

The rules only say what they recognise; when nothing fires they return {"other"}, the closest thing to "unknown"
(most unknown texts are indeed things like water or vitamins).
"""

import re
from functools import lru_cache
from pathlib import Path

import yaml

FUNCTIONS = Path(__file__).resolve().parents[2] / "data" / "taxonomy" / "functions.yaml"
E_NUMBER = re.compile(r"\be[\s-]?(\d{3,4})[a-z]?\b", re.IGNORECASE)
FALLBACK = "other"


@lru_cache(maxsize=1)
def taxonomy() -> dict:
    return yaml.safe_load(FUNCTIONS.read_text(encoding="utf-8"))


def labels() -> list[str]:
    return [f["id"] for f in taxonomy()["functions"]]


def e_number_function(text: str) -> str | None:
    match = E_NUMBER.search(text)
    if not match:
        return None
    number = int(match.group(1))
    return next((r["function"] for r in taxonomy()["e_number_ranges"] if r["from"] <= number <= r["to"]), None)


@lru_cache(maxsize=1)
def keyword_patterns() -> list[tuple[str, re.Pattern]]:
    """(function, whole-word pattern) for every example that is not itself an E-number."""
    patterns = []
    for function in taxonomy()["functions"]:
        for example in function.get("examples", []):
            if E_NUMBER.fullmatch(str(example)):
                continue
            patterns.append((function["id"], re.compile(rf"(?<!\w){re.escape(str(example).lower())}(?!\w)")))
    return patterns


def predict(text: str) -> set[str]:
    """Functions the rules recognise in `text`; {"other"} when none."""
    text = (text or "").lower()
    found = {f for f, pattern in keyword_patterns() if pattern.search(text)}
    by_e_number = e_number_function(text)
    if by_e_number:
        found.add(by_e_number)
    return found or {FALLBACK}
