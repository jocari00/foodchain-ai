"""Agent (C10) control logic with a scripted fake LLM: no network, no API key.

Uses the fixture data of the scenario tests (chocolates, a biscuit, bread; reliable cocoa model).
"""

import json

import pytest

from api import config
from api.agent import agent, llm, tools
from test_scenario import CATEGORY_IMPACT, client  # noqa: F401  (fixture)


def tool_call(name, args, id="c1"):
    arguments = args if isinstance(args, str) else json.dumps(args)
    return {"id": id, "type": "function", "function": {"name": name, "arguments": arguments}}


@pytest.fixture()
def fake_llm(monkeypatch):
    """Replace llm.chat with a script of replies; records the messages it was sent."""
    calls = []

    def install(*replies):
        script = list(replies)

        def chat(messages, tools=None):
            calls.append({"messages": [dict(m) for m in messages], "tools": tools})
            return script.pop(0)

        monkeypatch.setattr(llm, "chat", chat)
        return calls

    return install


def answer(text):
    return {"content": text, "tool_calls": []}


def test_scenario_question_calls_the_tool_and_returns_the_trace(client, fake_llm):
    calls = fake_llm(
        {"content": None, "tool_calls": [tool_call("run_scenario", {"commodity": "cocoa", "shock_pct": 40})]},
        answer("Chocolate prices would rise about 3.4%."),
    )
    r = client.post("/agent/chat", json={"message": "What if cocoa rises 40%?"}).json()
    assert r["answer"] == "Chocolate prices would rise about 3.4%."
    assert r["stopped"] == "answered" and r["steps"] == 2
    [call] = r["tool_calls"]
    assert call["tool"] == "run_scenario" and call["ok"]
    assert call["result"]["category_price_change_pct"] == pytest.approx(CATEGORY_IMPACT, abs=0.01)
    assert [p["code"] for p in call["result"]["most_exposed"]] == ["bar", "milk", "bisc"]
    # The tool result is sent back to the LLM, linked to its call id.
    tool_msg = calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "c1"
    assert "category_price_change_pct" in tool_msg["content"]


def test_tool_errors_are_returned_to_the_llm_not_raised(client, fake_llm):
    calls = fake_llm(
        {"content": None, "tool_calls": [
            tool_call("run_scenario", {"commodity": "palm_oil", "shock_pct": 40}, "a"),
            tool_call("get_weather", {}, "b"),
            tool_call("get_product", "{not json", "c"),
            tool_call("run_scenario", {"commodity": "cocoa", "shock_pct": 9000}, "d"),
        ]},
        answer("Palm oil is not covered yet."),
    )
    r = client.post("/agent/chat", json={"message": "palm oil +20%?"}).json()
    assert [c["ok"] for c in r["tool_calls"]] == [False, False, False, False]
    errors = [c["result"]["error"] for c in r["tool_calls"]]
    assert "not in scope" in errors[0]
    assert "Unknown tool" in errors[1]
    assert "not valid JSON" in errors[2]
    assert "between -90 and 500" in errors[3]
    assert len([m for m in calls[1]["messages"] if m["role"] == "tool"]) == 4


def test_step_limit_forces_a_final_answer_without_tools(client, fake_llm):
    loop = {"content": None, "tool_calls": [tool_call("list_commodities", {})]}
    calls = fake_llm(*[loop] * agent.MAX_STEPS, answer("Here is what I found."))
    r = client.post("/agent/chat", json={"message": "keep going"}).json()
    assert r["stopped"] == "step_limit"
    assert r["answer"] == "Here is what I found."
    assert len(r["tool_calls"]) == agent.MAX_STEPS
    assert calls[-1]["tools"] is None  # the last call cannot ask for more tools


def test_step_limit_survives_a_provider_error_on_the_last_call(client, fake_llm, monkeypatch):
    loop = {"content": None, "tool_calls": [tool_call("list_commodities", {})]}
    script = [loop] * agent.MAX_STEPS

    def chat(messages, tools=None):
        if script:
            return script.pop(0)
        raise llm.LLMError("groq: LLM returned HTTP 400: Tool choice is none, but model called a tool")

    monkeypatch.setattr(llm, "chat", chat)
    r = client.post("/agent/chat", json={"message": "keep going"})
    assert r.status_code == 200
    assert r.json()["stopped"] == "step_limit" and r.json()["answer"] in agent.STEP_LIMIT_ANSWER.values()


def test_history_is_kept_and_trimmed(client, fake_llm):
    calls = fake_llm(answer("ok"))
    history = [{"role": "user", "content": f"turn {i}"} for i in range(15)]
    client.post("/agent/chat", json={"message": "and now?", "history": history})
    sent = calls[0]["messages"]
    assert sent[0]["role"] == "system"
    assert [m["content"] for m in sent[1:-1]] == [f"turn {i}" for i in range(5, 15)]
    assert sent[-1]["content"] == "and now?\n\n(Answer in English.)"


def test_llm_unavailable_is_a_502(client, monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", "")
    monkeypatch.setattr(config, "PROVIDER_KEYS", {})
    r = client.post("/agent/chat", json={"message": "hi"})
    assert r.status_code == 502
    assert "LLM_API_KEY" in r.json()["detail"]


def test_get_product_tool_includes_exposure(client):
    result = tools.call("get_product", {"code": "bisc"})
    assert result["name"] == "Biscuit"
    assert {e["commodity"]: e["exposure_pct"] for e in result["commodity_exposure"]} == {"wheat": 50.0, "cocoa": 10.0}
    assert tools.call("get_product", {"code": "bread"})["commodity_exposure"] == [{
        "commodity": "wheat", "commodity_name": "Wheat", "exposure_pct": 70.0, "share_backed_by_declared_pct": 0.0}]
    assert "error" in tools.call("get_product", {"code": "nope"})


def test_tools_answer_in_the_questions_language(client):
    """QA-6: a Spanish question gets Spanish names back from the tools ("Trigo", not "wheat" or "Wheat")."""
    exposure = tools.call("get_product", {"code": "bread"}, lang="es")["commodity_exposure"]
    assert exposure[0]["commodity"] == "wheat" and exposure[0]["commodity_name"] == "Trigo"
    assert tools.call("run_scenario", {"commodity": "wheat", "shock_pct": 40}, lang="es")["commodity_name"] == "Trigo"
    # a stray "lang" from the model is ignored, never a crash
    assert "error" not in tools.call("get_product", {"code": "bread", "lang": "fr"})


def test_unreliable_model_gives_no_price_in_the_tool(client):
    result = tools.call("run_scenario", {"commodity": "wheat", "shock_pct": 40})
    assert result["price_model_reliable"] is False
    assert result["category_price_change_pct"] is None
    assert all(p["estimated_price_change_pct"] is None for p in result["most_exposed"])


def test_llm_responses_are_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", "test-key")
    monkeypatch.setattr(config, "LLM_FALLBACK_PROVIDER", "")
    monkeypatch.setattr(config, "LLM_CACHE_DIR", str(tmp_path))
    posts = []
    monkeypatch.setattr(llm, "_post", lambda provider, body: posts.append(body) or {"content": "hi", "reasoning": "x"})
    first = llm.chat([{"role": "user", "content": "hello"}])
    second = llm.chat([{"role": "user", "content": "hello"}])
    assert first == second == {"content": "hi", "tool_calls": [], "model": llm.model_name()}  # extra fields dropped
    assert len(posts) == 1


def test_retry_waits_for_retry_after_but_never_too_long():
    class R:
        def __init__(self, headers):
            self.headers = headers

    assert llm._wait(R({"retry-after": "3"}), 0) == 3.5
    assert llm._wait(R({"retry-after": "120"}), 0) == llm.MAX_WAIT_S
    assert llm._wait(R({}), 2) == 4.5          # no header: 1, 2, 4 s...
    assert llm._wait(None, 0) == 1.5           # network error: no response at all


@pytest.fixture()
def two_providers(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(config, "LLM_MODEL", "")
    monkeypatch.setattr(config, "LLM_API_KEY", "")
    monkeypatch.setattr(config, "PROVIDER_KEYS", {"groq": "g-key", "gemini": "m-key"})
    monkeypatch.setattr(config, "LLM_FALLBACK_PROVIDER", "gemini")
    monkeypatch.setattr(config, "LLM_FALLBACK_MODEL", "")
    monkeypatch.setattr(config, "LLM_CACHE_DIR", "")


def test_fallback_answers_when_the_main_provider_fails(two_providers, monkeypatch):
    calls = []

    def post(provider, body):
        calls.append((provider, body["model"]))
        if provider == "groq":
            raise llm.LLMError("HTTP 429")
        return {"content": "from gemini"}

    monkeypatch.setattr(llm, "_post", post)
    reply = llm.chat([{"role": "user", "content": "hi"}])
    assert reply["content"] == "from gemini" and reply["model"] == llm.PROVIDERS["gemini"][1]
    assert [c[0] for c in calls] == ["groq", "gemini"]


def test_both_providers_failing_is_one_error_with_both_reasons(two_providers, monkeypatch):
    def post(provider, body):
        raise llm.LLMError(f"{provider} down")

    monkeypatch.setattr(llm, "_post", post)
    with pytest.raises(llm.LLMError, match="groq: groq down .* gemini: gemini down"):
        llm.chat([{"role": "user", "content": "hi"}])
    monkeypatch.setattr(config, "PROVIDER_KEYS", {"groq": "g-key"})  # no key → no fallback
    assert llm.targets() == [("groq", llm.PROVIDERS["groq"][1])]


@pytest.mark.parametrize("message, reminder", [
    ("What if cocoa rises 40%?", "(Answer in English.)"),
    ("¿Qué pasa si el cacao sube un 40%?", "(Answer in Spanish.)"),
    ("Si el café baja un 20%, cuánto baja el precio", "(Answer in Spanish.)"),
])
def test_answer_language_is_restated_next_to_the_question(client, fake_llm, message, reminder):
    calls = fake_llm(answer("ok"))
    agent.run(message)
    last = calls[0]["messages"][-1]
    assert last["role"] == "user" and last["content"] == f"{message}\n\n{reminder}"


def test_no_language_reminder_without_a_clue(client, fake_llm):
    calls = fake_llm(answer("ok"))
    agent.run("Nocilla")
    assert calls[0]["messages"][-1]["content"] == "Nocilla"


def test_latex_in_answers_becomes_plain_text():
    """QA-5: the live model still wrote \\[ 2,35\\% \\times \\frac{7,2}{36,6} \\approx 0,5\\% \\] despite rule 13."""
    from api.agent.agent import plain_math
    raw = r"\[ 2,35\% \times \frac{7,2}{36,6} \approx 0,5\% \] y \text{Impacto Nutella}"
    assert plain_math(raw).split() == ["2,35%", "×", "7,2", "/", "36,6", "≈", "0,5%", "y", "Impacto", "Nutella"]
    assert plain_math("**+2,4 %** sin fórmulas") == "**+2,4 %** sin fórmulas"


class _Response:
    def __init__(self, status, text="", body=None):
        self.status_code, self.text, self._body, self.headers = status, text, body, {}

    def json(self):
        return self._body


def test_groq_tool_use_failed_is_retried(monkeypatch):
    """QA2-5: Groq answered 400 tool_use_failed (a malformed tool name from the model) once; a second try worked."""
    replies = [_Response(400, '{"error":{"code":"tool_use_failed","failed_generation":"search_products<|channel|>"}}'),
               _Response(200, body={"choices": [{"message": {"content": "ok"}}]})]
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "api_key", lambda provider: "test")
    assert llm._post("groq", {})["content"] == "ok"


def test_other_bad_requests_are_not_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: calls.append(1) or _Response(400, '{"error":"bad model"}'))
    monkeypatch.setattr(llm, "api_key", lambda provider: "test")
    with pytest.raises(llm.LLMError):
        llm._post("groq", {})
    assert len(calls) == 1


def test_latex_variants_seen_live_become_plain_text():
    """QA2-6: the live model then wrote \mathbf{} and \; too."""
    from api.agent.agent import plain_math
    out = plain_math(r"2,35% \times \frac{7,2}{36,6} \approx 0,46% \;≈\; \mathbf{0,5\%} \quad \text{fin}")
    assert out == "2,35% × 7,2 / 36,6 ≈ 0,46% ≈ **0,5%** fin"


def test_unlinked_bracketed_names_lose_their_brackets():
    """QA4-10: the live answer had "| [Cocoa Creme] | Mister CHOC |" next to real links."""
    from api.agent.agent import plain_math
    row = "| [Crema de Cacao Avellana](/en/products/8480000225115) | [Cocoa Creme] | Mister CHOC |"
    assert plain_math(row) == "| [Crema de Cacao Avellana](/en/products/8480000225115) | Cocoa Creme | Mister CHOC |"


def test_search_hits_carry_commodity_shares(client):
    """QA5-1: an open question no longer needs get_product for each hit."""
    hits = tools.call("search_products", {"query": "biscuit"})["results"]
    assert hits and all("commodity_exposure_pct" in h for h in hits)


def test_reformulate_tool_gives_points_not_letters(monkeypatch):
    """QA5-2: no Nutri-Score letters reach the model, so it can't state "estimated grade B"."""
    from api import copilot
    fake = {"product": {"name": "Cake"}, "goal": "nutriscore", "commodity": None,
            "original": {"nutri_grade": "d", "nutri_points": 18, "exposure_pct": 30.0},
            "reformulations": [{"changes": [], "nutri_grade": "b", "points_gained": 12, "exposure_cut_pp": 8.1, "why": "x"}],
            "caveats": [], "warnings": [], "note": None}
    monkeypatch.setattr(copilot, "reformulate", lambda req, lang: fake)
    out = tools.call("reformulate", {"code": "8410387012787"})
    assert "nutri_grade" not in out["original"] and "nutri_grade" not in out["reformulations"][0]
    assert out["reformulations"][0]["points_gained"] == 12
