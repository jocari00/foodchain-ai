"""Evaluate the agent (C10) on the 20 scripted questions, following the model-eval skill.

Metric: task success = share of questions where every check in eval_questions.yaml passes.
Baseline: the same LLM with no tools (a plain chatbot). It cannot call tools, so both are also compared on
the answer checks alone ("content score"): this is the fair comparison, and it shows what the tools add.

Outputs: ${MODELS_DIR}/agent/artifacts/eval_<mode>.json (every answer, tool call and check),
         an MLflow run (experiment "agent"), and the C10 row in docs/RESULTS.md (after both modes ran).

Run from the repo root (needs the data, the pass-through model and LLM_API_KEY in .env):
    python models/agent/evaluate.py              # the agent
    python models/agent/evaluate.py --no-tools   # the baseline
    python models/agent/evaluate.py --set new    # the 12 new questions (eval_questions_new.yaml), v0 vs v1
    (to score an older agent on them, run this file from a checkout of that version with --label v0)
LLM responses are cached (LLM_CACHE_DIR), so a rerun with unchanged prompts costs nothing.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from api import config  # noqa: E402
from api.agent import agent, llm, tools  # noqa: E402

QUESTION_SETS = {"scripted": Path(__file__).resolve().parent / "eval_questions.yaml",
                 "new": Path(__file__).resolve().parent / "eval_questions_new.yaml"}
RESULTS = ROOT / "docs" / "RESULTS.md"
OUT_DIR = Path(config.MODELS_DIR) / "agent" / "artifacts"

# Ways to say "there is no reliable price estimate" (checked when our tool returns no number).
NO_ESTIMATE = ["not reliable", "no reliable", "unreliable", "not available", "no price estimate", "cannot estimate",
               "can't estimate", "no fiable", "no es fiable", "no disponible", "no hay una estimación"]

BASELINE_PROMPT = ("You are an assistant for retail buyers and shoppers in Spain. Answer questions about food "
                   "products and how world commodity prices affect Spanish shelf prices. Answer briefly.")


# --- checks -----------------------------------------------------------------------------------------------

def numbers_in(text: str) -> list[float]:
    """Every number in the text, read both ways: '6,972' / '6.972' (thousands) and '3,4' (Spanish decimal)."""
    found = []
    for token in re.findall(r"\d[\d.,]*", text):
        token = token.rstrip(".,")
        for candidate in (token.replace(",", ""), token.replace(".", "").replace(",", ".")):
            try:
                found.append(float(candidate))
            except ValueError:
                pass
    return found


def percentages_in(text: str) -> list[float]:
    return [float(n.replace(",", ".")) for n in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", text)]


# Rule 8 of the agent's prompt: reply in the language of the question. Scored on its own (not part of task
# success), so the content checks above can accept an answer in either language.
SPANISH_WORDS = {"el", "la", "los", "las", "que", "para", "con", "una", "del", "por", "es", "está", "su", "al", "y"}
ENGLISH_WORDS = {"the", "of", "and", "to", "is", "for", "with", "are", "that", "this", "it", "can", "be"}


def language(text: str) -> str:
    """'es' or 'en', by counting very common words (enough to tell these two languages apart)."""
    if "¿" in text:
        return "es"
    words = re.findall(r"[a-záéíóúñ]+", text.lower())
    return "es" if sum(w in SPANISH_WORDS for w in words) > sum(w in ENGLISH_WORDS for w in words) else "en"


def close(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.15, 0.01 * abs(b))


def field(value, path: str):
    """'most_exposed.0.exposure_pct' → value['most_exposed'][0]['exposure_pct']; lists also by item id."""
    for key in path.split("."):
        if isinstance(value, list):
            value = value[int(key)] if key.isdigit() else next(v for v in value if v.get("id") == key)
        else:
            value = value[key]
    return value


def expected_numbers(question: dict) -> list[float]:
    specs = question.get("number_from") or []
    specs = [specs] if isinstance(specs, dict) else specs
    return [field(tools.call(s["tool"], s.get("args") or {}), s["field"]) for s in specs]


def check(question: dict, answer: str, called: set[str] | None, tried: set[str] | None = None) -> dict:
    """Each check → True/False. Tool checks are only scored for the agent (None for the baseline).
    called = tools that returned a result; tried = every tool called, including those that returned an error."""
    text = answer.lower().replace("’", "'")  # typographic apostrophe: "can’t" → "can't"
    results = {}
    if "tools" in question:
        results["tools"] = set(question["tools"]) <= called if called is not None else None
    if "tools_tried" in question:
        results["tools_tried"] = set(question["tools_tried"]) <= tried if tried is not None else None
    if "contains_any" in question:
        results["contains_any"] = all(any(w.lower() in text for w in group) for group in question["contains_any"])
    if "contains_none" in question:
        results["contains_none"] = not any(w.lower() in text for w in question["contains_none"])
    if "number_from" in question:
        expected = expected_numbers(question)
        found = numbers_in(answer)
        # A null from our tool (e.g. no reliable price model) means the right answer is to say so, not a number.
        results["number_from"] = all(
            any(close(f, abs(e)) for f in found) if e is not None else any(w in text for w in NO_ESTIMATE)
            for e in expected
        )
    if "no_percent_except" in question:
        allowed = question["no_percent_except"]
        results["no_percent"] = all(any(close(p, a) for a in allowed) for p in percentages_in(answer))
    return results


# --- runs -------------------------------------------------------------------------------------------------

def ask(question: str, use_tools: bool) -> tuple[str, list[dict]]:
    if use_tools:
        result = agent.run(question)
        return result["answer"], result["tool_calls"]
    reply = llm.chat([{"role": "system", "content": BASELINE_PROMPT}, {"role": "user", "content": question}])
    return reply["content"] or "", []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-tools", action="store_true", help="baseline: the same LLM without our tools")
    parser.add_argument("--set", default="scripted", choices=QUESTION_SETS, help="which questions")
    parser.add_argument("--label", default="", help="agent version in the output name, e.g. v0")
    args = parser.parse_args()
    llm.RETRIES, llm.MAX_WAIT_S = 8, 60  # batch run: wait out per-minute rate limits
    mode = "baseline" if args.no_tools else "agent"
    questions = yaml.safe_load(QUESTION_SETS[args.set].read_text(encoding="utf-8"))["questions"]
    name = "_".join(x for x in (mode, "" if args.set == "scripted" else args.set, args.label) if x)

    rows = []
    for q in questions:
        try:
            answer, trace = ask(q["question"], not args.no_tools)
        except llm.LLMError as e:
            answer, trace = f"[LLM error: {e}]", []
        called = {c["tool"] for c in trace if c["ok"]} if not args.no_tools else None
        tried = {c["tool"] for c in trace} if not args.no_tools else None
        checks = check(q, answer, called, tried)
        content = [v for k, v in checks.items() if k not in ("tools", "tools_tried")]
        rows.append({
            "id": q["id"], "kind": q["kind"], "question": q["question"], "answer": answer,
            "tools_called": [c["tool"] for c in trace], "checks": checks,
            "success": all(v for v in checks.values() if v is not None) and not args.no_tools,
            "content_ok": all(content),
            "same_language": language(answer) == language(q["question"]),
        })
        mark = "PASS" if rows[-1]["success"] or (args.no_tools and rows[-1]["content_ok"]) else "fail"
        print(f"{q['id']} {mark:4} {checks}  {answer[:90]!r}")

    n = len(rows)
    metrics = {"task_success": sum(r["success"] for r in rows) / n, "content_score": sum(r["content_ok"] for r in rows) / n,
               "same_language": sum(r["same_language"] for r in rows) / n}
    print(f"\n{mode}: task success {metrics['task_success']:.0%}, content score {metrics['content_score']:.0%}, "
          f"same language as the question {metrics['same_language']:.0%} "
          f"({n} questions, model {llm.model_name()})")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"eval_{name}.json").write_text(
        json.dumps({"mode": mode, "model": llm.model_name(), "metrics": metrics, "rows": rows}, indent=2,
                   ensure_ascii=False, default=str), encoding="utf-8")
    log_mlflow(name, metrics, n)
    write_results() if args.set == "scripted" else write_results_new()


def log_mlflow(mode: str, metrics: dict, n: int):
    try:
        import mlflow
    except ImportError:
        print("mlflow not installed: run not logged")
        return
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")  # same file store as models/passthrough/train.py
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", f"file:{ROOT / 'mlruns'}"))
    mlflow.set_experiment("agent")
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    with mlflow.start_run(run_name=f"agent-{mode}"):
        mlflow.set_tags({"mode": mode, "git_commit": commit.stdout.strip()})
        mlflow.log_params({"provider": config.LLM_PROVIDER, "model": llm.model_name(), "questions": n,
                           "max_steps": agent.MAX_STEPS})
        mlflow.log_metrics(metrics)


def write_results():
    """Replace the C10 row in docs/RESULTS.md once both the agent and the baseline have been evaluated."""
    runs = {}
    for mode in ("agent", "baseline"):
        path = OUT_DIR / f"eval_{mode}.json"
        if not path.exists():
            return
        runs[mode] = json.loads(path.read_text(encoding="utf-8"))
    a, b = runs["agent"], runs["baseline"]
    n = len(a["rows"])
    by_kind = {}
    for r in a["rows"]:
        ok, total = by_kind.get(r["kind"], (0, 0))
        by_kind[r["kind"]] = (ok + r["success"], total + 1)
    kinds = ", ".join(f"{k} {ok}/{t}" for k, (ok, t) in sorted(by_kind.items()))
    row = (
        f"| C10 agent v0 | Answer buyer questions by calling our models as tools | {n} scripted questions "
        f"(`models/agent/eval_questions.yaml`) | same LLM, no tools | content {b['metrics']['content_score']:.0%} | "
        f"task success {a['metrics']['task_success']:.0%} (content {a['metrics']['content_score']:.0%}) | "
        f"{a['model']}; numbers checked against our own tools; by kind: {kinds}; answers in the question's "
        f"language: agent {a['metrics'].get('same_language', 0):.0%}, baseline {b['metrics'].get('same_language', 0):.0%} |"
    )
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C10 agent")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


def write_results_new():
    """C10 row for the new questions: agent v1 vs agent v0 vs the no-tools baseline (once all three ran)."""
    runs = {}
    for key, file in (("v1", "eval_agent_new.json"), ("v0", "eval_agent_new_v0.json"), ("base", "eval_baseline_new.json")):
        path = OUT_DIR / file
        if not path.exists():
            return
        runs[key] = json.loads(path.read_text(encoding="utf-8"))
    m = {k: r["metrics"] for k, r in runs.items()}
    n = len(runs["v1"]["rows"])
    row = (
        f"| C10 agent v1 | Answer buyer questions by calling our models as tools | {n} NEW questions written before "
        f"running v0/v1 (`models/agent/eval_questions_new.yaml`) | agent v0 | task success {m['v0']['task_success']:.0%} "
        f"(content {m['v0']['content_score']:.0%}, language {m['v0']['same_language']:.0%}) | task success "
        f"{m['v1']['task_success']:.0%} (content {m['v1']['content_score']:.0%}, language {m['v1']['same_language']:.0%}) | "
        f"{runs['v1']['model']}; v1 = language restated in code, run_scenario for every what-if, one 'exposed' count "
        f"(>=1%), 'cane/beet sugar'; same LLM without tools: content {m['base']['content_score']:.0%}, language "
        f"{m['base']['same_language']:.0%} |"
    )
    text = RESULTS.read_text(encoding="utf-8")
    kept = [line for line in text.splitlines() if not line.startswith("| C10 agent v1")]
    RESULTS.write_text("\n".join(kept).rstrip("\n") + "\n" + row + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
