"""Ingredient functions (C6): what an ingredient DOES in a recipe. The reformulation Copilot (C9) calls this.

    GET /ingredients/functions?text=lecitina de soja&text=azúcar     (1 to 50 texts)
    -> {"results": [{"text": "lecitina de soja", "functions": ["emulsifier"], "source": "table"}, ...]}

`source` says where the answer comes from:
- "table": the C6 hybrid (rules OR embeddings classifier), scored in batch for every known ingredient into
  ${DATA_DIR}/features/ingredient_functions.parquet (models/functions/classify.py);
- "rules": the keyword rules + E-number ranges (models/functions/rules.py), for texts not in the table, or when the
  table has not been built. The API container has no torch, so it never runs the embeddings model itself.
Labels: data/taxonomy/functions.yaml. v0 accuracy: see the C6 row of docs/RESULTS.md (modest).
"""

import threading

import duckdb
from fastapi import APIRouter, Query

from api import config
from models.functions import rules

router = APIRouter(tags=["functions"])

_table: dict[str, list[str]] | None = None
_lock = threading.Lock()


def table_path() -> str:
    return f"{config.DATA_DIR.rstrip('/')}/features/ingredient_functions.parquet"


def normalize(text: str) -> str:
    """Same idea as data/ingredients.py: lowercase, no underscores, collapsed spaces, trimmed punctuation."""
    return " ".join(text.lower().replace("_", " ").split()).strip(" .,;:*-")


def _load() -> dict[str, list[str]]:
    path = table_path()
    try:
        con = duckdb.connect()
        if path.startswith("s3://"):
            con.sql("INSTALL httpfs; LOAD httpfs; CREATE SECRET (TYPE s3, PROVIDER credential_chain)")
        rows = con.sql(f"SELECT text, functions FROM '{path}'").fetchall()
    except Exception:  # not built yet (or no access): the rules answer everything
        return {}
    return {normalize(text): functions.split("|") for text, functions in rows if text and functions}


def lookup_table() -> dict[str, list[str]]:
    global _table
    with _lock:
        if _table is None:
            _table = _load()
        return _table


def reset():
    """Forget the cached table (tests, or after a new batch scoring)."""
    global _table
    with _lock:
        _table = None


def classify(text: str) -> dict:
    key = normalize(text)
    table = lookup_table()
    if key in table:
        return {"text": text, "functions": table[key], "source": "table"}
    return {"text": text, "functions": sorted(rules.predict(key)), "source": "rules"}


@router.get("/ingredients/functions")
def ingredient_functions(text: list[str] = Query(min_length=1, max_length=50)):
    """Functions of 1 to 50 ingredient texts (repeat `text`)."""
    return {"results": [classify(t) for t in text if t.strip()]}
