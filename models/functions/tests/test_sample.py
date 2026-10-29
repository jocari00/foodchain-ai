from pathlib import Path

import yaml

from models.functions.sample_test_set import suggest

RANGES = yaml.safe_load((Path(__file__).resolve().parents[3] / "data/taxonomy/functions.yaml").read_text(
    encoding="utf-8"))["e_number_ranges"]


def test_e_number_suggestions():
    assert suggest("e322", None, RANGES) == "emulsifier"
    assert suggest("lecitina de soja", "en:e322", RANGES) == "emulsifier"
    assert suggest("colorante (E-150d)", None, RANGES) == "colour"
    assert suggest("e 330", None, RANGES) == "acidity_regulator"
    assert suggest("e1422", None, RANGES) == "thickener_gelling"
    assert suggest("azúcar", "en:sugar", RANGES) is None
    assert suggest("e999999", None, RANGES) is None
