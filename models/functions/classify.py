"""Score ingredient texts with the C6 hybrid (rules OR embeddings classifier) and write the lookup table the API reads.

    python models/functions/classify.py     # reads clean/unique_ingredients.parquet, writes features/ingredient_functions.parquet

The table is the "batch scoring" step of the architecture (like features/exposure.parquet): the API Lambda has no
torch, so it looks ingredients up in this table and falls back to the keyword rules (api/functions.py) for texts that
are not in it. Needs the trained model from `python models/functions/train.py` at ${MODELS_DIR}/functions/.

Output: ${DATA_DIR}/features/ingredient_functions.parquet   text, functions ("fat|protein"), source ("hybrid")
"""

import os
import sys
from pathlib import Path

import joblib
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

from models.functions import rules  # noqa: E402


def predict_hybrid(texts: list[str], embeddings: np.ndarray, bundle: dict) -> list[list[str]]:
    """Functions per text: every label the classifier gives p >= threshold, plus what the rules recognise.
    The rules' fallback "other" is not added (it only means "nothing matched"); "other" appears only if the classifier says so."""
    labels = bundle["labels"]
    proba = np.column_stack([np.zeros(len(texts)) if m is None else m.predict_proba(embeddings)[:, 1]
                             for m in bundle["models"]])
    out = []
    for text, p in zip(texts, proba):
        found = {labels[j] for j in np.flatnonzero(p >= bundle["threshold"])}
        recognised = rules.predict(text)
        if recognised != {rules.FALLBACK}:
            found |= recognised
        out.append(sorted(found) or [rules.FALLBACK])
    return out


def main():
    import storage
    from models.functions import train

    models_dir = os.getenv("MODELS_DIR", "./models").rstrip("/")
    bundle = joblib.load(Path(models_dir) / "functions" / "classifier.joblib")
    con = storage.connect()
    source = storage.path("clean", "unique_ingredients.parquet")
    texts = [row[0] for row in con.sql(f"SELECT text FROM '{source}' WHERE text IS NOT NULL").fetchall()]
    print(f"{len(texts)} ingredient texts")
    functions = []
    for start in range(0, len(texts), 2000):
        chunk = texts[start:start + 2000]
        functions += predict_hybrid(chunk, train.embed(chunk), bundle)
    import pandas as pd

    frame = pd.DataFrame({"text": texts, "functions": ["|".join(f) for f in functions], "source": "hybrid"})
    out = storage.path("features", "ingredient_functions.parquet")
    storage.ensure_parent(out)
    con.register("frame", frame)
    con.sql(f"COPY frame TO '{out}' (FORMAT parquet)")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
