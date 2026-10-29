"""LLM-label the most frequent ingredient texts: TRAINING data for the linker (issue #7, component C1).

Input:  ${DATA_DIR}/clean/unique_ingredients.parquet, data/taxonomy/commodities.yaml,
        data/labels/linker_test.csv (the hand-labelled test texts: EXCLUDED from training)
Output: ${DATA_DIR}/features/linker_train.parquet      text, commodity, llm_model   (top N texts, test excluded)
        ${DATA_DIR}/features/linker_test_llm.parquet   the same LLM on the 300 test texts (an extra baseline for
                                                        models/linker/evaluate.py; never used for training)

The prompt is built from commodities.yaml (descriptions, examples in ES/CA/EN, exclusions, ambiguous cases), so
the YAML stays the single source of truth. Texts go in batches; answers are cached (LLM_CACHE_DIR), so a rerun,
or a run that stopped on a rate limit, only pays for the missing batches.

Run from the repo root: python models/linker/llm_label.py [--n 4000] [--batch 50]
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

import storage  # noqa: E402
from api import config  # noqa: E402
from api.agent import llm  # noqa: E402

TAXONOMY = ROOT / "data" / "taxonomy" / "commodities.yaml"
TEST_SHEET = ROOT / "data" / "labels" / "linker_test.csv"


def system_prompt() -> str:
    tax = yaml.safe_load(TAXONOMY.read_text(encoding="utf-8"))
    lines = [
        "You label food ingredient texts from Spanish supermarket products (Spanish, Catalan, English, French...) "
        "with the commodity they are made from.",
        "",
        "Commodities (answer with the id):",
    ]
    for c in tax["commodities"]:
        examples = "; ".join(", ".join(v) for v in c["include"].values())
        lines.append(f"- {c['id']}: {c['description']} Examples: {examples}. NOT: {', '.join(map(str, c['exclude']))}.")
        if c.get("notes"):
            lines.append(f"  Note: {c['notes']}")
    lines += ["- none: anything else.", "", "Rules:"] + [f"- {r}" for r in tax["rules"]]
    lines += ["", "Ambiguous texts -> none:"] + [f"- {', '.join(a['texts'])} ({a['why']})" for a in tax["ambiguous"]]
    lines += [
        "",
        'Answer ONLY with a JSON object mapping each input number to one id, e.g. {"0": "cocoa", "1": "none"}.',
    ]
    return "\n".join(lines)


VALID = {"cocoa", "coffee", "sugar", "wheat", "sunflower_oil", "none"}


def parse(content: str, n: int) -> list[str | None]:
    """The model's JSON → one id per input (None when missing or invalid)."""
    match = re.search(r"\{.*\}", content or "", re.DOTALL)
    try:
        answer = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        answer = {}
    labels = [str(answer.get(str(i), "")).strip().lower() for i in range(n)]
    return [label if label in VALID else None for label in labels]


def label(texts: list[str], batch: int, prompt: str) -> tuple[list[str | None], list[str | None]]:
    """One label per text, and the model that gave it (the fallback provider's model if the main one failed)."""
    out, models = [], []
    for start in range(0, len(texts), batch):
        chunk = texts[start:start + batch]
        numbered = "\n".join(f"{i}: {t}" for i, t in enumerate(chunk))
        try:
            reply = llm.chat([{"role": "system", "content": prompt}, {"role": "user", "content": numbered}])
            labels, model = parse(reply["content"], len(chunk)), reply["model"]
        except llm.LLMError as e:
            print(f"  batch {start // batch}: {e}")
            labels, model = [None] * len(chunk), None
        out += labels
        models += [model] * len(chunk)
        done = sum(x is not None for x in out)
        print(f"  {min(start + batch, len(texts))}/{len(texts)} texts, {done} labelled", flush=True)
    return out, models


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=4000, help="most frequent texts to label")
    parser.add_argument("--batch", type=int, default=50)
    args = parser.parse_args()
    # Free tiers limit tokens per minute: wait for the provider's Retry-After instead of skipping batches.
    llm.RETRIES, llm.MAX_WAIT_S = 8, 60
    # Free-tier quotas are per model and per day: labelling 4,000 texts with the agent's model used up its whole
    # daily quota on 28 Oct and left the agent without tokens. Set LABEL_LLM_MODEL (e.g. openai/gpt-oss-20b)
    # to label with a different model. The current labels were made with openai/gpt-oss-120b.
    if os.getenv("LABEL_LLM_MODEL"):
        config.LLM_MODEL = os.environ["LABEL_LLM_MODEL"]
    if not TEST_SHEET.exists():
        sys.exit(f"{TEST_SHEET} is missing: run models/linker/sample_test_set.py first (test texts are excluded).")
    test_texts = pd.read_csv(TEST_SHEET).text.tolist()
    unique = storage.path("clean", "unique_ingredients.parquet")
    df = storage.connect().sql(
        f"SELECT text, n_products FROM '{unique}' WHERE text IS NOT NULL AND length(text) BETWEEN 2 AND 80 "
        "ORDER BY n_products DESC, text").df()
    train_texts = df[~df.text.isin(test_texts)].head(args.n).text.tolist()
    prompt = system_prompt()

    for name, texts in [("linker_train", train_texts), ("linker_test_llm", test_texts)]:
        print(f"{name}: labelling {len(texts)} texts with {llm.model_name()}")
        labels, models = label(texts, args.batch, prompt)
        result = pd.DataFrame({"text": texts, "commodity": labels, "llm_model": models})
        missing = result.commodity.isna().sum()
        result = result.dropna(subset=["commodity"])
        out = storage.path("features", f"{name}.parquet")
        storage.write_parquet(result, out)
        print(f"Wrote {out}: {len(result)} rows ({missing} unlabelled, rerun to retry them)")
        print(result.commodity.value_counts().to_string(), "\n")


if __name__ == "__main__":
    main()
