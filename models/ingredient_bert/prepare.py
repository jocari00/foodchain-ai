"""Ingredient BERT (C7) data: one product = one sequence of ingredient tokens, split by product.

Input:  ${DATA_DIR}/clean/ingredients.parquet (data/ingredients.py): one row per (product, ingredient).
Token:  the OFF ingredient id ("en:sugar") when there is one, else the normalized text. The id is the same in every
        language, so "azucar" and "sugar" share a token. All nesting levels, in reading order (column idx).
Split:  by product (hash of the barcode + seed), 80 / 10 / 10 train / val / test. Fixed, so every run and every
        machine gets the same test products.
Vocabulary: built on the TRAIN split only (tokens seen at least MIN_COUNT times); the rest become [UNK].
"""

import hashlib
from collections import Counter

PAD, UNK, CLS, SEP, MASK = range(5)
SPECIAL = ["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]
SEED = 8
MAX_LEN = 64
MIN_COUNT = 5
MAX_VOCAB = 8000


def load_sequences(path: str, limit_products: int = 0) -> dict[str, list[str]]:
    """code -> ingredient tokens in reading order. `limit_products` > 0 keeps only the first N products (smoke runs)."""
    import storage

    rows = storage.connect().sql(f"""
        SELECT code, COALESCE(ingredient_id, text_norm) AS token
        FROM '{path}'
        WHERE COALESCE(ingredient_id, text_norm) IS NOT NULL
        ORDER BY code, idx
    """).fetchall()
    sequences: dict[str, list[str]] = {}
    for code, token in rows:
        if limit_products and code not in sequences and len(sequences) >= limit_products:
            continue
        sequences.setdefault(code, []).append(token)
    return sequences


def split_of(code: str, seed: int = SEED) -> str:
    bucket = int(hashlib.md5(f"{seed}:{code}".encode()).hexdigest()[:8], 16) % 100
    return "train" if bucket < 80 else "val" if bucket < 90 else "test"


def split_sequences(sequences: dict[str, list[str]], seed: int = SEED) -> dict[str, list[list[str]]]:
    out = {"train": [], "val": [], "test": []}
    for code in sorted(sequences):
        out[split_of(code, seed)].append(sequences[code])
    return out


def build_vocab(train: list[list[str]], min_count: int = MIN_COUNT, max_size: int = MAX_VOCAB) -> dict[str, int]:
    counts = Counter(token for seq in train for token in seq)
    kept = [t for t, n in counts.most_common(max_size - len(SPECIAL)) if n >= min_count]
    vocab = {token: i for i, token in enumerate(SPECIAL)}
    vocab.update({token: len(SPECIAL) + i for i, token in enumerate(kept)})
    return vocab


def encode(tokens: list[str], vocab: dict[str, int], max_len: int = MAX_LEN) -> list[int]:
    """[CLS] t1 ... tn [SEP], cut to max_len; unknown tokens are [UNK]."""
    ids = [vocab.get(t, UNK) for t in tokens[: max_len - 2]]
    return [CLS, *ids, SEP]


def encode_all(split: list[list[str]], vocab: dict[str, int], max_len: int = MAX_LEN) -> list[list[int]]:
    return [encode(seq, vocab, max_len) for seq in split if seq]
