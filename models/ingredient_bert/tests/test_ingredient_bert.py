"""Ingredient BERT (C7): data split, vocabulary, fixed masks, baselines and a tiny training run (no real data)."""

import random

import duckdb
import pandas as pd
import pytest

from models.ingredient_bert import evaluate, prepare, train

TEMPLATES = [["en:sugar", "en:cocoa", "en:milk", "en:soy-lecithin"],
             ["en:wheat-flour", "en:water", "en:salt", "en:yeast"],
             ["en:sunflower-oil", "en:salt", "en:potato"]]


def synthetic(n_products=400, seed=1):
    rng = random.Random(seed)
    return {f"{100000 + i}": list(rng.choice(TEMPLATES)) for i in range(n_products)}


def write_ingredients_parquet(path, sequences):
    rows = [{"code": code, "idx": i, "ingredient_id": tok, "text_norm": tok.split(":")[-1]}
            for code, toks in sequences.items() for i, tok in enumerate(toks)]
    con = duckdb.connect()
    con.register("frame", pd.DataFrame(rows))
    con.sql(f"COPY frame TO '{path.as_posix()}' (FORMAT PARQUET)")


def test_split_is_by_product_fixed_and_roughly_80_10_10():
    seqs = synthetic(2000)
    first = prepare.split_sequences(seqs)
    assert first == prepare.split_sequences(seqs)  # deterministic
    sizes = {k: len(v) for k, v in first.items()}
    assert sum(sizes.values()) == 2000
    assert 1500 < sizes["train"] < 1700 and 100 < sizes["val"] < 300 and 100 < sizes["test"] < 300
    assert prepare.split_of("123", seed=1) in ("train", "val", "test")


def test_vocab_uses_train_counts_only_and_unknown_becomes_unk():
    train = [["a", "a", "a", "b"], ["a", "c"]]
    vocab = prepare.build_vocab(train, min_count=2, max_size=100)
    assert set(vocab) == set(prepare.SPECIAL) | {"a"}  # b and c are too rare
    assert prepare.encode(["a", "b", "zzz"], vocab) == [prepare.CLS, vocab["a"], prepare.UNK, prepare.UNK, prepare.SEP]


def test_encode_cuts_to_max_len_keeping_cls_and_sep():
    vocab = {**{t: i for i, t in enumerate(prepare.SPECIAL)}, "a": 5}
    ids = prepare.encode(["a"] * 100, vocab, max_len=10)
    assert len(ids) == 10 and ids[0] == prepare.CLS and ids[-1] == prepare.SEP


def test_fixed_masks_are_repeatable_and_never_touch_special_or_unk_tokens():
    encoded = [[prepare.CLS, 5, 6, prepare.UNK, 7, 8, prepare.SEP]] * 20
    cases = evaluate.fixed_masks(encoded)
    assert cases == evaluate.fixed_masks(encoded)
    for masked, positions, original in cases:
        assert positions and all(masked[p] == prepare.MASK for p in positions)
        assert all(original[p] not in (prepare.UNK, prepare.CLS, prepare.SEP) for p in positions)
        assert [m for i, m in enumerate(masked) if i not in positions] == [o for i, o in enumerate(original) if i not in positions]


def test_bigram_baseline_beats_unigram_on_ordered_data_and_falls_back_when_prev_is_unseen():
    vocab = prepare.build_vocab([t for t in TEMPLATES for _ in range(10)], min_count=1)
    train = prepare.encode_all([t for t in TEMPLATES for _ in range(50)], vocab)
    scores = evaluate.evaluate_baselines(train, train)
    assert scores["bigram"]["top1"] > scores["unigram"]["top1"]
    assert scores["unigram"]["n"] == scores["bigram"]["n"] > 0
    base = evaluate.FrequencyBaselines(train)
    masked = [prepare.CLS, prepare.MASK, prepare.MASK, prepare.SEP]
    assert base.predict_bigram(masked, 2) == base.unigram_top  # previous token is masked -> unigram list


def test_masking_a_batch_labels_only_real_tokens():
    torch = pytest.importorskip("torch")
    ids = torch.tensor([[prepare.CLS, 5, 6, 7, 8, prepare.SEP], [prepare.CLS, 9, prepare.SEP, 0, 0, 0]])
    inputs, labels = train.mask_batch(ids, 20, torch.Generator().manual_seed(0))
    assert (labels != -100).any()
    assert (labels[ids < len(prepare.SPECIAL)] == -100).all()
    assert (labels[labels != -100] == ids[labels != -100]).all()


def test_tiny_model_trains_and_beats_the_unigram_baseline(tmp_path, monkeypatch):
    pytest.importorskip("transformers")
    data = tmp_path / "ingredients.parquet"
    write_ingredients_parquet(data, synthetic(600))
    monkeypatch.setattr(train, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(train, "RESULTS", tmp_path / "RESULTS.md")
    (tmp_path / "RESULTS.md").write_text("| Model | Task |\n|---|---|\n| C1 linker v0 | x |\n", encoding="utf-8")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"file:{tmp_path / 'mlruns'}")
    train.main(["--data-path", str(data), "--epochs", "4", "--hidden", "32", "--layers", "1", "--heads", "2",
                "--min-count", "1", "--batch-size", "32", "--max-len", "16", "--lr", "0.005"])
    metrics = __import__("json").loads((tmp_path / "out" / "metrics.json").read_text())["scores"]
    assert metrics["model"]["top5"] >= metrics["unigram"]["top5"]
    assert (tmp_path / "out" / "vocab.json").exists() and (tmp_path / "out" / "config.json").exists()
    results = (tmp_path / "RESULTS.md").read_text(encoding="utf-8")
    assert "| C1 linker v0 | x |" in results and "| C7 Ingredient BERT v0 |" in results  # only the C7 row is touched


def test_not_enough_products_stops_with_a_clear_message(tmp_path):
    data = tmp_path / "ingredients.parquet"
    write_ingredients_parquet(data, synthetic(3))
    with pytest.raises(SystemExit):
        train.main(["--data-path", str(data), "--min-count", "1"])
