"""Ingredient BERT (C7) evaluation: masked-token accuracy, top-1 and top-5, model vs frequency baselines.

The same fixed masks are used for the model and the baselines: in every test product, ~15% of the real ingredient
tokens (at least one) are replaced by [MASK] with a fixed seed. Positions whose true token is [UNK] are skipped
for everyone (no model can name a token outside the vocabulary).

Baselines (counts from the TRAIN split only):
- unigram: always the most frequent tokens (top-1 = the most frequent one, top-5 = the five most frequent);
- bigram: the most frequent tokens that followed the previous token in train (falls back to the unigram list
  when the previous token is unseen or itself masked).
"""

import random
from collections import Counter, defaultdict

from models.ingredient_bert.prepare import CLS, MASK, SEP, SPECIAL, UNK

MASK_RATE = 0.15
EVAL_SEED = 8
TOP_K = 5


def fixed_masks(encoded: list[list[int]], rate: float = MASK_RATE, seed: int = EVAL_SEED) -> list[tuple[list[int], list[int], list[int]]]:
    """(masked ids, masked positions, original ids) per product; products with no maskable token are dropped."""
    rng = random.Random(seed)
    out = []
    for ids in encoded:
        candidates = [i for i in range(1, len(ids) - 1) if ids[i] not in (UNK, CLS, SEP)]
        if not candidates:
            continue
        positions = sorted(rng.sample(candidates, max(1, round(rate * len(candidates)))))
        masked = list(ids)
        for p in positions:
            masked[p] = MASK
        out.append((masked, positions, ids))
    return out


class FrequencyBaselines:
    def __init__(self, train: list[list[int]]):
        self.unigram: Counter = Counter()
        self.bigram: dict[int, Counter] = defaultdict(Counter)
        for ids in train:
            for prev, nxt in zip(ids, ids[1:]):
                if nxt >= len(SPECIAL):
                    self.unigram[nxt] += 1
                    self.bigram[prev][nxt] += 1
        self.unigram_top = [t for t, _ in self.unigram.most_common(TOP_K)]

    def predict_unigram(self, masked: list[int], position: int) -> list[int]:
        return self.unigram_top

    def predict_bigram(self, masked: list[int], position: int) -> list[int]:
        prev = masked[position - 1]
        top = [t for t, _ in self.bigram[prev].most_common(TOP_K)] if prev != MASK and prev in self.bigram else []
        return (top + [t for t in self.unigram_top if t not in top])[:TOP_K]


def score(predict, cases: list[tuple[list[int], list[int], list[int]]]) -> dict:
    """predict(masked, position) -> up to TOP_K token ids, best first. Returns top-1 / top-5 accuracy and counts."""
    n = top1 = top5 = 0
    for masked, positions, ids in cases:
        for p in positions:
            guess = predict(masked, p)
            n += 1
            top1 += bool(guess) and guess[0] == ids[p]
            top5 += ids[p] in guess[:TOP_K]
    return {"n": n, "top1": top1 / n if n else 0.0, "top5": top5 / n if n else 0.0}

def evaluate_baselines(train: list[list[int]], test: list[list[int]]) -> dict:
    cases = fixed_masks(test)
    base = FrequencyBaselines(train)
    return {"unigram": score(base.predict_unigram, cases), "bigram": score(base.predict_bigram, cases)}


def model_predictor(model, batch_size: int = 256):
    """Predictions for all fixed masks at once (batched): {(product row, position): top-5 token ids}."""
    import torch

    def run(cases) -> dict[tuple[int, int], list[int]]:
        model.eval()
        table = {}
        with torch.no_grad():
            for start in range(0, len(cases), batch_size):
                chunk = cases[start:start + batch_size]
                width = max(len(m) for m, _, _ in chunk)
                ids = torch.zeros(len(chunk), width, dtype=torch.long)
                attn = torch.zeros(len(chunk), width, dtype=torch.long)
                for r, (m, _, _) in enumerate(chunk):
                    ids[r, :len(m)] = torch.tensor(m)
                    attn[r, :len(m)] = 1
                logits = model(input_ids=ids, attention_mask=attn).logits
                logits[:, :, :len(SPECIAL)] = float("-inf")  # never predict [PAD] / [UNK] / [MASK] ...
                for r, (_, positions, _) in enumerate(chunk):
                    for p in positions:
                        table[(start + r, p)] = logits[r, p].topk(TOP_K).indices.tolist()
        return table

    return run

def evaluate_model(model, test: list[list[int]]) -> dict:
    cases = fixed_masks(test)
    table = model_predictor(model)(cases)
    n = top1 = top5 = 0
    for row, (_, positions, ids) in enumerate(cases):
        for p in positions:
            guess = table[(row, p)]
            n += 1
            top1 += guess[0] == ids[p]
            top5 += ids[p] in guess
    return {"n": n, "top1": top1 / n if n else 0.0, "top5": top5 / n if n else 0.0}