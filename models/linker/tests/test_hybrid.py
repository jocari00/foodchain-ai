import numpy as np

from models.linker import train


class FakeClassifier:
    classes_ = np.array(["cocoa", "none", "sugar"])

    def __init__(self, proba):
        self.proba = np.array(proba)

    def predict_proba(self, X):
        return self.proba


def test_rules_win_and_the_model_only_rescues_confident_misses():
    clf = FakeClassifier([
        [0.10, 0.10, 0.80],   # rules say cocoa → cocoa (rules win, even against a confident model)
        [0.05, 0.15, 0.80],   # rules say none, model confident sugar → sugar
        [0.10, 0.30, 0.60],   # rules say none, model not confident enough → none
        [0.05, 0.90, 0.05],   # rules say none, model says none → none
    ])
    rules = ["cocoa", "none", "none", "none"]
    assert list(train.hybrid(clf, None, rules)) == ["cocoa", "sugar", "none", "none"]
