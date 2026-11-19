"""Function classifier (C6): rules baseline, label matrix, metrics and a cross-validation run on fake embeddings."""

import numpy as np
import pandas as pd
import pytest

from models.functions import rules, train


def test_rules_use_e_number_ranges_and_yaml_examples():
    assert rules.predict("lecitina de soja (E-322)") >= {"emulsifier"}
    assert "preservative" in rules.predict("e202")
    assert "sweetener" in rules.predict("azúcar")
    assert rules.predict("harina de trigo integral") >= {"structure"}  # example 'harina de trigo' as a whole phrase


def test_rules_match_whole_words_only_and_fall_back_to_other():
    assert rules.predict("sal") == {"flavouring"}
    assert "flavouring" not in rules.predict("salmón")  # 'sal' inside another word does not count
    assert rules.predict("agua") == {"other"}
    assert rules.predict("zzzz qqqq") == {rules.FALLBACK}
    assert rules.predict("") == {rules.FALLBACK}


def test_labels_come_from_the_yaml():
    labels = rules.labels()
    assert len(labels) == 15 and {"sweetener", "other", "not_an_ingredient"} <= set(labels)


def test_label_matrix_is_multi_hot():
    y = train.to_matrix([["fat", "protein"], ["fat"]], ["fat", "protein", "colour"])
    assert y.tolist() == [[1, 1, 0], [1, 0, 0]]


def test_scores_macro_averages_over_labels_including_absent_ones():
    y = np.array([[1, 0], [0, 1]])
    perfect = train.scores(y, y, ["a", "b"])
    assert perfect["macro_f1"] == 1.0 and perfect["micro_f1"] == 1.0
    half = train.scores(y, np.array([[1, 0], [0, 0]]), ["a", "b"])
    assert half["per_label"] == {"a": 1.0, "b": 0.0} and half["macro_f1"] == 0.5


def test_classifier_gives_probability_zero_to_a_label_never_seen_in_training():
    X = np.eye(4)
    y = np.array([[1, 0], [1, 0], [0, 0], [0, 0]])
    models = train.fit_classifier(X, y)
    proba = train.predict_proba(models, X)
    assert (proba[:, 1] == 0).all() and proba[0, 0] > proba[2, 0]


def test_hybrid_is_rules_or_confident_classifier_and_ignores_the_rules_fallback():
    labels = ["fat", "sweetener", "other"]
    rules_matrix = np.array([[1, 0, 0], [0, 0, 1], [0, 0, 1]])  # row 2 and 3: nothing matched -> fallback "other"
    proba = np.array([[0.1, 0.9, 0.0], [0.2, 0.4, 0.1], [0.1, 0.1, 0.9]])
    assert train.hybrid(rules_matrix, proba, labels).tolist() == [[1, 1, 0], [0, 0, 0], [0, 0, 1]]

def test_cross_validation_beats_the_most_common_label_on_separable_data():
    rng = np.random.default_rng(0)
    labels = ["sweetener", "fat", "other"]
    cls = np.repeat([0, 1, 2], 20)
    embeddings = np.eye(3)[cls] + rng.normal(0, 0.05, (60, 3))
    texts = ["azúcar"] * 20 + ["aceite de girasol"] * 20 + ["zzzz"] * 20
    y = np.eye(3, dtype=int)[cls]
    result = train.cross_validate(texts, embeddings, y, labels, folds=5)
    assert result["classifier"]["macro_f1"] > 0.9
    assert result["classifier"]["macro_f1"] > result["most_common_label"]["macro_f1"]
    assert set(result) == {"most_common_label", "keyword_rules", "classifier", "hybrid"}


def test_unknown_labels_in_the_sheet_are_refused(tmp_path):
    path = tmp_path / "sheet.csv"
    pd.DataFrame({"text": ["x"], "functions": ["sweetener|not-a-label"]}).to_csv(path, index=False)
    with pytest.raises(SystemExit):
        train.load_sheet(path)


def test_the_committed_sheet_is_labelled_and_uses_known_labels():
    sheet = train.load_sheet()
    assert len(sheet) >= 250 and sheet.text.is_unique
