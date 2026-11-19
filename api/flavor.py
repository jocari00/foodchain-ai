"""Flavor similarity (C8): which ingredients taste alike, for reformulation (C9) and the agent.

    GET /ingredients/{name}/similar-flavor?limit=5

Reads ${DATA_DIR}/clean/flavor_compounds.parquet and flavor_categories.parquet (data/flavorgraph.py), once.
Refined sugars, oils and starches answer `neutral: true` (no flavor of their own); ingredients outside FlavorGraph's
417 base ingredients answer with `matched_to: null` and a note. Method and metric: models/flavor/.
"""

import threading

import duckdb
from fastapi import APIRouter, HTTPException, Query

from api import config
from models.flavor.similarity import FlavorSpace, load_from

router = APIRouter(tags=["flavor"])
_space: FlavorSpace | None = None
_lock = threading.Lock()


class DataNotAvailable(Exception):
    pass


def space() -> FlavorSpace:
    global _space
    if _space is None:
        with _lock:
            if _space is None:
                base = config.DATA_DIR.rstrip("/")
                con = duckdb.connect()
                if base.startswith("s3://"):
                    con.sql("INSTALL httpfs; LOAD httpfs; CREATE SECRET (TYPE s3, PROVIDER credential_chain)")
                try:
                    _space = load_from(f"{base}/clean/flavor_compounds.parquet",
                                       f"{base}/clean/flavor_categories.parquet", con)
                except duckdb.Error as e:
                    raise DataNotAvailable(f"Flavor data not found in {base}/clean: run data/flavorgraph.py") from e
    return _space


@router.get("/ingredients/{name}/similar-flavor")
def similar_flavor(name: str, limit: int = Query(5, ge=1, le=20)):
    """The ingredients whose flavor compounds are most like `name` (an ingredient name or OFF id, e.g. en:cocoa)."""
    try:
        return space().similar(name, limit)
    except DataNotAvailable as e:
        raise HTTPException(status_code=503, detail=str(e))
