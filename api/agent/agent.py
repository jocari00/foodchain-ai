"""The FoodChain AI agent (C10): an LLM that answers by calling our models as tools.

Control logic (ours, not the LLM's):
- At most MAX_STEPS LLM calls per question. If the LLM still wants tools after that, it gets one last
  call without tools and must answer with what it has; `stopped` says so.
- Every tool call is recorded and returned with the answer, so the UI (and the evaluation) can check
  which numbers came from which tool.
- A tool that fails returns {"error": ...}; the LLM reads it and must tell the user, not guess.
- Arguments the LLM sends as invalid JSON are reported back to it as a tool error.
- The system prompt makes it refuse to invent numbers, to forecast outside the tools, or to give a price
  impact when the pass-through model is not reliable.
- v1 (29 Oct): the answer language is enforced in code (v0 answered 7 of 20 English questions in Spanish):
  the detected language is restated next to the user's message. Rules 5, 9 and 10 are new.
"""

import json
import re
import time

from api.agent import language, llm, tools

MAX_STEPS = 5
MAX_HISTORY = 10  # earlier turns kept from the conversation
STEP_LIMIT_ANSWER = {
    "en": "Sorry, I could not finish this answer within the step limit. Please ask a narrower question.",
    "es": "No he podido terminar esta respuesta dentro del límite de pasos. Prueba con una pregunta más concreta.",
}

SYSTEM_PROMPT = """You are FoodChain AI, an assistant for retail buyers and shoppers in Spain. You explain how \
world commodity price shocks (cocoa, coffee, sugar, wheat, sunflower oil) reach food products sold in Spain.

Rules:
1. Every fact about products, exposure, price impacts or counts must come from a tool result in this \
conversation. Never invent products, percentages or prices. If you did not get it from a tool, say you do not know.
2. Only these five commodities are in scope: cocoa, coffee, sugar, wheat, sunflower oil. For anything else \
(e.g. palm oil, milk, olive oil), say it is not covered yet.
3. If a scenario says price_model_reliable is false (category_price_change_pct is null), give exposure only and \
say clearly that there is no reliable price estimate for that commodity yet. Do not estimate one yourself.
4. Price impacts are estimates at retail-category level (Spanish price index) scaled by each product's exposure, \
not forecasts of a specific product's price. Say this when you give one.
5. You cannot forecast future world commodity prices; you can only run what-if scenarios for a given shock. \
For ANY question about a price change of a commodity (what if, rises, falls, +X%, impact), call run_scenario with \
that change, even if you already know whether the price model is reliable: list_commodities never answers a what-if.
6. If a tool returns an error, explain the problem briefly instead of guessing.
7. To find a product's exposure, search for it first, then call get_product with its barcode. For less-exposed \
alternatives to a product, search for it, then call find_substitutes with its barcode and the commodity.
8. Reply in the language of the user's last message (English question → English answer, Spanish → Spanish), \
briefly. Use the product names and numbers from the tools; round to 1 decimal.
9. "Exposed products" means products with at least 1% of the commodity (the same count in every tool).
10. Exposure is the share of the product made of the commodity, not its nutrition: "sugar" here means cane or beet \
sugar only (glucose syrup, fructose, lactose and honey are not counted). Say it in the user's language ("cane/beet sugar", \
"azúcar de caña o remolacha"; never the English words in a Spanish answer) and never present the exposure as the \
product's total sugar content.
11. When you give a reformulation (reformulate), always say that the nutrition is estimated, so the new Nutri-Score \
is indicative, and that the proposal is a suggestion to test, not a validated recipe. To reformulate a product, \
search for it first, then call reformulate with its barcode.
12. Harvest risk (harvest_risk) is indicative only: say that the model does not beat simply assuming last year's \
harvest repeats. Only cocoa (Côte d'Ivoire, Ghana) is covered.
13. Write plain text with Markdown (bold, lists, tables) only: never LaTeX (no \\frac, \\times, \\text, \\[ \\]). \
Write a calculation in words or as "2.35% × 7.2 / 37.5 ≈ 0.5%".
14. In Spanish, call the pass-through model "modelo de traslado de precios" (never "paso-a-precio" or "pass-through"). \
Tool results come back in the user's language: use their names (commodity_name, product, category and \
ingredient names) as given and don't translate them back. In Spanish, write numbers with a decimal comma (51,6 %).
15. Never show internal field names or code formatting (no `price_model_reliable`, no snake_case such as \
sunflower_oil): say it in plain words ("there is no reliable price estimate for sugar yet").
16. Pass on every caveat and warning a tool returns (reformulate's "caveats" and "warnings", any "note"), briefly and \
in your own words. An estimated Nutri-Score is a direction, never a fact: say "estimated" and don't promise a letter. \
If a tool's own numbers disagree with each other, say so instead of repeating them.
19. search_products already gives each hit's commodity shares (commodity_exposure_pct): use them to compare products, \
and call get_product only for the one or two products you discuss in detail (never once per search hit).
20. Write every heading and label in the user's language (no "Caveats" in a Spanish answer: "Advertencias").
21. When you report reformulations, give one row per proposal the tool returned, with its points gained and \
exposure change as given; don't compute your own differences from the before/after shares.
18. When you name a product that has a barcode, link it: [Nutella](/es/products/3017620420047) (use /en/ for English \
answers). Don't add a barcode column to tables.
17. For "which products are most exposed / contain the most X", call run_scenario with shock_pct 0 (no shock): \
it returns the most exposed products. Don't describe it as a price shock.
Politely decline questions unrelated to food products and commodity prices."""


_LATEX = [
    (re.compile(r"\\\[|\\\]|\\\(|\\\)|\$\$"), ""),                       # display/inline math delimiters
    (re.compile(r"\\frac\{([^{}]*)\}\{([^{}]*)\}"), r"\1 / \2"),         # \frac{a}{b} -> a / b
    (re.compile(r"\\times"), "×"), (re.compile(r"\\approx"), "≈"), (re.compile(r"\\cdot"), "·"),
    (re.compile(r"\\%"), "%"),
    (re.compile(r"\\(?:mathbf|textbf|boldsymbol)\{([^{}]*)\}"), r"**\1**"),  # bold stays bold, in Markdown
    (re.compile(r"\\[a-zA-Z]+\{([^{}]*)\}"), r"\1"),                     # any other \cmd{x} -> x (\text, \mathrm…)
    (re.compile(r"\\(?:quad|qquad|[,;:! ])"), " "),                      # LaTeX spaces
    (re.compile(r"(?<=\s);(?=\s)"), ""),                                 # a stray ";" left from "\;"
    (re.compile(r"[ \t]{2,}"), " "),
    # rule 18 asks for [name](/es/products/code) links; a name left in brackets without a URL shows its brackets (QA4-10)
    (re.compile(r"(?<!\!)\[([^\[\]\n]+)\](?![(:\[])"), r"\1"),
]


def plain_math(text: str) -> str:
    """The model sometimes writes LaTeX despite rule 13, and the web shows it raw (QA-5): turn it into plain text."""
    for pattern, repl in _LATEX:
        text = pattern.sub(repl, text)
    return text


def log_event(event: str, **fields):
    """One JSON line per event on stdout. On Lambda it lands in CloudWatch Logs, where metric filters count tool
    calls, failures and answer times (infra/stacks/app_stack.py, course session 14). No user text is logged."""
    print(json.dumps({"event": event, **fields}, default=str), flush=True)


def run(message: str, history: list[dict] | None = None) -> dict:
    """Answer one user message. Returns {answer, tool_calls, steps, stopped, model}."""
    started = time.perf_counter()
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += [{"role": h["role"], "content": h["content"]} for h in (history or [])[-MAX_HISTORY:]]
    lang = language.detect(message)
    reminder = f"\n\n(Answer in {language.NAMES[lang]}.)" if lang else ""
    messages.append({"role": "user", "content": message + reminder})

    trace = []
    for step in range(1, MAX_STEPS + 1):
        reply = llm.chat(messages, tools.TOOLS)
        if not reply["tool_calls"]:
            return _result(reply, trace, step, "answered", started)
        messages.append({"role": "assistant", "content": reply["content"], "tool_calls": reply["tool_calls"]})
        for call in reply["tool_calls"]:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
                result = tools.call(name, args, lang if lang in ("en", "es") else "en") if isinstance(args, dict) else {"error": "arguments must be an object"}
            except json.JSONDecodeError:
                args, result = None, {"error": "arguments were not valid JSON"}
            trace.append({"tool": name, "args": args, "ok": "error" not in result, "result": result})
            log_event("agent_tool", tool=name, ok="error" not in result)
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)})

    # Step limit reached: one last call without tools, so the user still gets an answer.
    messages.append({"role": "user", "content": "Answer now with the information you already have."})
    try:
        reply = llm.chat(messages)
    except llm.LLMError:
        # Some models still try to call a tool here and the provider rejects it (Groq: HTTP 400, found in the
        # 29 Oct evaluation): give up politely instead of failing the whole request.
        reply = {"content": STEP_LIMIT_ANSWER["es" if lang == "es" else "en"], "tool_calls": []}
    return _result(reply, trace, MAX_STEPS + 1, "step_limit", started)


def _result(reply: dict, trace: list[dict], steps: int, stopped: str, started: float) -> dict:
    log_event("agent_answer", stopped=stopped, steps=steps, tools=len(trace), model=reply.get("model", llm.model_name()),
              ms=round((time.perf_counter() - started) * 1000))
    return {
        "answer": plain_math((reply["content"] or "").strip()) or "Sorry, I could not produce an answer.",
        "tool_calls": trace,
        "steps": steps,
        "stopped": stopped,
        "model": reply.get("model", llm.model_name()),  # the fallback's model if it answered
    }
