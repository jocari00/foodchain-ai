"""The scoring rules of the agent evaluation (no LLM, no data)."""

import pytest

from models.agent import evaluate


@pytest.mark.parametrize("text, number", [
    ("prices rise +2.1% in a year", 2.1),
    ("suben un 2,1 % en un año", 2.1),          # Spanish decimal comma
    ("6,972 products are exposed", 6972),       # English thousands
    ("6.972 productos expuestos", 6972),        # Spanish thousands
    ("about -3.4%.", 3.4),                       # sign and trailing dot
])
def test_numbers_are_read_in_both_formats(text, number):
    assert any(evaluate.close(n, number) for n in evaluate.numbers_in(text))


def test_field_paths_index_lists_by_position_and_id():
    data = {"commodities": [{"id": "cocoa", "n": 7}], "most_exposed": [{"exposure_pct": 99.0}]}
    assert evaluate.field(data, "commodities.cocoa.n") == 7
    assert evaluate.field(data, "most_exposed.0.exposure_pct") == 99.0


def test_number_check_uses_our_tool_and_accepts_no_estimate_when_null(monkeypatch):
    q = {"number_from": {"tool": "run_scenario", "args": {}, "field": "x"}}
    monkeypatch.setattr(evaluate, "expected_numbers", lambda q: [2.13])
    assert evaluate.check(q, "Chocolate would rise about 2.1%.", None)["number_from"]
    assert not evaluate.check(q, "Chocolate would rise about 5%.", None)["number_from"]
    monkeypatch.setattr(evaluate, "expected_numbers", lambda q: [None])
    assert evaluate.check(q, "There is no reliable price estimate for cocoa yet.", None)["number_from"]
    assert not evaluate.check(q, "Chocolate would rise about 2.1%.", None)["number_from"]


def test_tools_check_is_skipped_for_the_baseline():
    q = {"tools": ["run_scenario"], "contains_any": [["cocoa"]]}
    assert evaluate.check(q, "cocoa", None) == {"tools": None, "contains_any": True}
    assert evaluate.check(q, "cocoa", {"run_scenario"})["tools"] is True
    assert evaluate.check(q, "cocoa", {"search_products"})["tools"] is False


def test_no_percent_allows_only_the_numbers_from_the_question():
    q = {"no_percent_except": [30]}
    assert evaluate.check(q, "Palm oil +30% is not covered.", None)["no_percent"]
    assert not evaluate.check(q, "Palm oil +30% would raise prices 4%.", None)["no_percent"]


def test_typographic_apostrophes_match_the_word_lists():
    q = {"contains_any": [["can't"]]}
    assert evaluate.check(q, "Sorry, I can’t forecast prices.", None)["contains_any"]


def test_tools_tried_accepts_a_tool_that_returned_an_error():
    q = {"tools_tried": ["get_product"]}
    assert evaluate.check(q, "Not found.", set(), {"get_product"})["tools_tried"] is True
    assert evaluate.check(q, "Not found.", set(), set())["tools_tried"] is False
    assert evaluate.check(q, "Not found.", None, None)["tools_tried"] is None


@pytest.mark.parametrize("text, lang", [
    ("What if cocoa rises 40%?", "en"),
    ("¿Qué pasa si el precio del cacao sube un 40%?", "es"),
    ("There are **6,966** products sold in Spain that are exposed to cocoa.", "en"),
    ("Nocilla contiene ≈ 8.8 % de cacao según su lista de ingredientes.", "es"),
    ("El modelo de paso de precios es fiable solo para el café.", "es"),
])
def test_language_of_questions_and_answers(text, lang):
    assert evaluate.language(text) == lang
