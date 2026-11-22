"""The agent tools for C4 (harvest_risk), C6 (ingredient_functions) and C9 (reformulate), with fakes (#83)."""

import pytest
from fastapi import HTTPException

from api import i18n, copilot, radar
from api.agent import tools

RISK = {"countries": [
    {"iso3": "CIV", "year": 2025, "bad_harvest_probability": 0.21, "name": "Côte d'Ivoire", "commodity": "cocoa",
     "lat": 7.5, "lon": -5.5, "world_share_pct": 40},
    {"iso3": "GHA", "year": 2025, "bad_harvest_probability": 0.587, "name": "Ghana", "commodity": "cocoa",
     "lat": 7.9, "lon": -1.0, "world_share_pct": 14}],
    "model": {"auc": 0.7, "baselines_auc": {"persistence": 0.75}, "drivers": {}}}


@pytest.fixture()
def risk(monkeypatch):
    monkeypatch.setattr(radar, "risk", lambda: RISK)


def test_harvest_risk_in_percent_with_ids_and_caveat(risk):
    out = tools.call("harvest_risk", {"commodity": "cocoa"})
    assert [(c["id"], c["bad_harvest_probability_pct"]) for c in out["countries"]] == [("CIV", 21.0), ("GHA", 58.7)]
    assert out["model"]["baselines_auc"]["persistence"] == 0.75 and "Indicative" in out["note"]


def test_harvest_risk_other_commodities_and_missing_model(risk, monkeypatch):
    assert tools.call("harvest_risk", {"commodity": "coffee"})["countries"] == []
    assert "not in scope" in tools.call("harvest_risk", {"commodity": "palm_oil"})["error"]
    monkeypatch.setattr(radar, "risk", lambda: {"countries": [], "model": None})
    assert "not available" in tools.call("harvest_risk", {"commodity": "cocoa"})["error"]


def test_ingredient_functions(tmp_path, monkeypatch):
    # The keyword rules only: an empty DATA_DIR, so a locally built features/ingredient_functions.parquet (C6) can't
    # change the answer on a teammate's machine.
    from api import config, functions
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    functions.reset()
    out = tools.call("ingredient_functions", {"ingredients": ["lecitina de soja", "azúcar", " "]})
    assert [(r["text"], r["functions"]) for r in out["results"]] == [("lecitina de soja", ["emulsifier"]),
                                                                   ("azúcar", ["sweetener"])]
    assert "error" in tools.call("ingredient_functions", {"ingredients": []})
    functions.reset()


FAKE = {
    "product": {"code": "111", "name": "Nocilla", "printed_nutriscore": "e"}, "goal": "both", "commodity": "cocoa",
    "original": {"recipe": [], "nutri_points": 24, "nutri_grade": "e", "exposure_pct": 7.4,
                 "share_without_nutrient_profile_pct": 0},
    "reformulations": [{"recipe": [], "changes": [{"id": "en:sugar", "name": "azúcar", "from_pct": 55, "to_pct": 45}],
                        "nutri_points": 20, "nutri_grade": "d", "points_gained": 4, "exposure_pct": 6.0,
                        "exposure_cut_pp": 1.4, "constraints": {}, "why": "Moves 10 points from azúcar to avellanas."}],
    "checks": {}, "caveats": ["Nutrition is estimated ..."], "note": None,
}


def test_reformulate_keeps_caveats_and_changes(monkeypatch):
    seen = {}

    def fake(req):
        seen.update(req.model_dump())
        return FAKE
    monkeypatch.setattr(copilot, "_reformulate", fake)
    # the tool now localises through the API's own route (QA-6); with no product data here, keep the result as is
    monkeypatch.setattr(i18n, "copilot_response", lambda result, lang: result)
    out = tools.call("reformulate", {"code": "111", "goal": "nutriscore"})
    assert seen["code"] == "111" and seen["goal"] == "nutriscore" and seen["max_results"] == 2
    assert out["caveats"] == ["Nutrition is estimated ..."]
    assert out["reformulations"][0]["changes"] == [{"name": "azúcar", "from_pct": 55, "to_pct": 45}]
    # no letter grades reach the model (QA5-2): points only
    assert "nutri_grade" not in out["original"] and out["reformulations"][0]["points_gained"] == 4


def test_reformulate_errors_are_returned_not_raised(monkeypatch):
    def fail(req):
        raise HTTPException(status_code=404, detail="No product with code 999")
    monkeypatch.setattr(copilot, "_reformulate", fail)
    assert tools.call("reformulate", {"code": "999"}) == {"error": "No product with code 999"}
    assert "Bad arguments" in tools.call("reformulate", {"code": "111", "goal": "cheaper"})["error"]


def test_prompt_tells_the_agent_to_give_the_caveats():
    from api.agent import agent
    assert "estimated" in agent.SYSTEM_PROMPT and "harvest_risk" in agent.SYSTEM_PROMPT
