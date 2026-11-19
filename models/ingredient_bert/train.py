"""Ingredient BERT (C7) v0: a tiny BERT trained from scratch to fill in a masked ingredient (model-eval skill).

Task:      a product is a sequence of ingredient tokens; hide ~15% and predict them (masked language model).
Baseline:  most frequent token (unigram) and most frequent token after the previous one (bigram), from train counts.
Metric:    masked-token accuracy, top-1 and top-5, on the held-out test products (split by product, fixed seed).
Model:     BertForMaskedLM (Hugging Face) from a fresh config: 2 layers, hidden 128, 4 heads, word-level vocabulary
           of ingredient tokens, max length 64. Trains on CPU; stops after --max-minutes whatever the epoch.

Input:  ${DATA_DIR}/clean/ingredients.parquet
Output: ${MODELS_DIR}/ingredient_bert/ (model + vocab.json + metrics.json), MLflow run (experiment "ingredient_bert"),
        the C7 row in docs/RESULTS.md.

Run from the repo root: python models/ingredient_bert/train.py [--limit-products 20000 --epochs 1]   (smoke run)
"""

import argparse
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

import storage  # noqa: E402
from models.ingredient_bert import evaluate, prepare  # noqa: E402

RESULTS = ROOT / "docs" / "RESULTS.md"
MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
OUT_DIR = Path(MODELS_DIR) / "ingredient_bert"


def parse_args(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--data-path", default=None, help="default: DATA_DIR/clean/ingredients.parquet")
    p.add_argument("--limit-products", type=int, default=0, help="smoke runs: only the first N products")
    p.add_argument("--epochs", type=int, default=3)
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--lr", type=float, default=1e-3)
    p.add_argument("--max-len", type=int, default=prepare.MAX_LEN)
    p.add_argument("--hidden", type=int, default=128)
    p.add_argument("--layers", type=int, default=2)
    p.add_argument("--heads", type=int, default=4)
    p.add_argument("--min-count", type=int, default=prepare.MIN_COUNT)
    p.add_argument("--max-vocab", type=int, default=prepare.MAX_VOCAB)
    p.add_argument("--max-minutes", type=float, default=40, help="stop training after this long (wall clock)")
    p.add_argument("--seed", type=int, default=prepare.SEED)
    return p.parse_args(argv)


def build_model(args, vocab_size: int):
    from transformers import BertConfig, BertForMaskedLM

    config = BertConfig(vocab_size=vocab_size, hidden_size=args.hidden, num_hidden_layers=args.layers,
                        num_attention_heads=args.heads, intermediate_size=args.hidden * 4,
                        max_position_embeddings=args.max_len, pad_token_id=prepare.PAD)
    return BertForMaskedLM(config)


def mask_batch(ids, vocab_size: int, generator):
    """BERT masking on a padded batch: 15% of real tokens; 80% [MASK], 10% random token, 10% unchanged."""
    import torch

    special = ids < len(prepare.SPECIAL)
    chosen = (torch.rand(ids.shape, generator=generator) < evaluate.MASK_RATE) & ~special
    if not chosen.any():  # keep at least one target per batch
        candidates = (~special).nonzero()
        if len(candidates) == 0:
            return ids, torch.full_like(ids, -100)
        r, c = candidates[0]
        chosen[r, c] = True
    labels = torch.where(chosen, ids, torch.full_like(ids, -100))
    roll = torch.rand(ids.shape, generator=generator)
    inputs = ids.clone()
    inputs[chosen & (roll < 0.8)] = prepare.MASK
    random_tokens = torch.randint(len(prepare.SPECIAL), vocab_size, ids.shape, generator=generator)
    swap = chosen & (roll >= 0.8) & (roll < 0.9)
    inputs[swap] = random_tokens[swap]
    return inputs, labels


def pad(batch: list[list[int]]):
    import torch

    width = max(len(s) for s in batch)
    ids = torch.zeros(len(batch), width, dtype=torch.long)
    for i, s in enumerate(batch):
        ids[i, :len(s)] = torch.tensor(s)
    return ids, (ids != prepare.PAD).long()


def fit(model, train: list[list[int]], vocab_size: int, args) -> dict:
    import torch

    torch.manual_seed(args.seed)
    generator = torch.Generator().manual_seed(args.seed)
    rng = random.Random(args.seed)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr)
    started, history, stopped_early = time.time(), [], False
    for epoch in range(args.epochs):
        model.train()
        order = list(range(len(train)))
        rng.shuffle(order)
        total, batches = 0.0, 0
        for start in range(0, len(order), args.batch_size):
            ids, attn = pad([train[i] for i in order[start:start + args.batch_size]])
            inputs, labels = mask_batch(ids, vocab_size, generator)
            loss = model(input_ids=inputs, attention_mask=attn, labels=labels).loss
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            total, batches = total + loss.item(), batches + 1
            if (time.time() - started) / 60 > args.max_minutes:
                stopped_early = True
                break
        history.append(total / max(batches, 1))
        print(f"epoch {epoch + 1}/{args.epochs}: loss {history[-1]:.3f} ({(time.time() - started) / 60:.1f} min)")
        if stopped_early:
            print(f"Stopped at --max-minutes {args.max_minutes}")
            break
    return {"epochs_run": len(history), "loss": history, "minutes": (time.time() - started) / 60,
            "stopped_early": stopped_early}


def main(argv=None):
    args = parse_args(argv)
    path = args.data_path or storage.path("clean", "ingredients.parquet")
    sequences = prepare.load_sequences(path, args.limit_products)
    split = prepare.split_sequences(sequences, args.seed)
    vocab = prepare.build_vocab(split["train"], args.min_count, args.max_vocab)
    enc = {name: prepare.encode_all(seqs, vocab, args.max_len) for name, seqs in split.items()}
    print(f"{len(sequences)} products: train {len(enc['train'])}, val {len(enc['val'])}, test {len(enc['test'])}; "
          f"vocabulary {len(vocab)} tokens")
    if not enc["train"] or not enc["test"]:
        raise SystemExit("Not enough products to train and test: use more data (or a larger --limit-products).")

    baselines = evaluate.evaluate_baselines(enc["train"], enc["test"])
    model = build_model(args, len(vocab))
    training = fit(model, enc["train"], len(vocab), args)
    scores = {"model": evaluate.evaluate_model(model, enc["test"]), **baselines}
    for name, s in scores.items():
        print(f"{name}: top-1 {s['top1']:.3f}, top-5 {s['top5']:.3f} (n={s['n']} masked tokens)")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(OUT_DIR)
    (OUT_DIR / "vocab.json").write_text(json.dumps(vocab, ensure_ascii=False), encoding="utf-8")
    (OUT_DIR / "metrics.json").write_text(json.dumps({"scores": scores, "training": training, "args": vars(args)},
                                                     indent=2), encoding="utf-8")
    print(f"Saved {OUT_DIR}")
    log_mlflow(args, scores, training, len(vocab), {k: len(v) for k, v in enc.items()})
    write_results(scores, training, args, len(vocab), {k: len(v) for k, v in enc.items()})


def log_mlflow(args, scores, training, vocab_size, sizes):
    import mlflow

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("ingredient_bert")
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout
    except OSError:
        commit = ""
    with mlflow.start_run(run_name="ingredient-bert-v0"):
        mlflow.set_tag("git_commit", commit.strip())
        mlflow.log_params({**vars(args), "vocab_size": vocab_size, **{f"n_{k}": v for k, v in sizes.items()}})
        mlflow.log_metrics({f"{name}_{m}": s[m] for name, s in scores.items() for m in ("top1", "top5")})
        mlflow.log_metrics({"train_minutes": training["minutes"], "final_loss": training["loss"][-1]})


def write_results(scores, training, args, vocab_size, sizes):
    if not RESULTS.exists():
        print(f"{RESULTS} not found: C7 row not written.")
        return
    baselines = {k: v for k, v in scores.items() if k != "model"}
    best = max(baselines, key=lambda k: baselines[k]["top1"])
    m, b = scores["model"], baselines[best]
    others = "; ".join(f"{k} top-1 {v['top1']:.1%}, top-5 {v['top5']:.1%}" for k, v in baselines.items())
    row = (f"| C7 Ingredient BERT v0 | Predict a masked ingredient in a product's ingredient list | "
           f"{m['n']} masked tokens in {sizes['test']} held-out products (split by product, seed {args.seed}) | "
           f"{best} (best baseline) | top-1 {b['top1']:.1%} | top-1 {m['top1']:.1%}, top-5 {m['top5']:.1%} | "
           f"BERT from scratch ({args.layers} layers, hidden {args.hidden}, {vocab_size} ingredient tokens, max length "
           f"{args.max_len}), {training['epochs_run']} epochs, {training['minutes']:.0f} min on CPU; "
           f"{sizes['train']} training products; baselines: {others} |")
    kept = [line for line in RESULTS.read_text(encoding="utf-8").splitlines() if not line.startswith("| C7 ")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
