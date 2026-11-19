"use client";

import Link from "next/link";
import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { AgentReply, AgentToolCall, ChatTurn } from "@/lib/api";

const EXAMPLES = [
  "¿Cuánto subiría la Nutella si el cacao sube un 40%?",
  "Which products are most exposed to coffee prices?",
  "Dame una alternativa a la Nocilla con menos cacao",
];

type Message = ChatTurn & { reply?: AgentReply; error?: boolean };

export default function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(text: string) {
    const question = text.trim();
    if (!question || busy) return;
    // Earlier turns go to the agent as history (failed answers are left out).
    const history: ChatTurn[] = messages.filter((m) => !m.error).map(({ role, content }) => ({ role, content }));
    setMessages((m) => [...m, { role: "user", content: question }]);
    setInput("");
    setBusy(true);
    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: question, history }),
      });
      const data = await response.json();
      const answer: Message = response.ok
        ? { role: "assistant", content: data.answer, reply: data }
        : { role: "assistant", content: errorText(data.detail), error: true };
      setMessages((m) => [...m, answer]);
    } catch (error) {
      setMessages((m) => [...m, { role: "assistant", content: `Could not reach the assistant: ${String(error)}`, error: true }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="chat">
      {messages.length === 0 && (
        <div className="stack">
          <p className="small muted">Start with one of these, or write your own:</p>
          <div className="row">
            {EXAMPLES.map((q) => (
              <button key={q} type="button" className="btn btn-quiet" onClick={() => send(q)}>{q}</button>
            ))}
          </div>
        </div>
      )}

      <ol className="chat-log" aria-live="polite">
        {messages.map((m, i) => (
          <li key={i} className={`chat-msg chat-${m.role}${m.error ? " chat-error" : ""}`}>
            {m.role === "assistant" && m.reply && <Steps calls={m.reply.tool_calls} />}
            <div className="prose">
              {/* The agent answers in Markdown (bold numbers, tables); the user's text is shown as typed. */}
              {m.role === "assistant" && !m.error ? <Markdown remarkPlugins={[remarkGfm]}>{m.content}</Markdown> : m.content}
            </div>
            {m.reply && (
              <p className="fine">
                {m.reply.model}
                {m.reply.stopped === "step_limit" && ", stopped at the step limit"}
              </p>
            )}
          </li>
        ))}
        {busy && <li className="chat-msg chat-assistant muted">Checking our models…</li>}
      </ol>

      <form className="searchbar chat-input" onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <input
          className="input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about a product or a price shock, in any language"
          maxLength={1000}
          aria-label="Your question"
        />
        <button className="btn" type="submit" disabled={busy || !input.trim()}>Ask</button>
      </form>
    </div>
  );
}

// What the assistant looked up before answering, one readable line per tool call; raw data one click away.
function Steps({ calls }: { calls: AgentToolCall[] }) {
  if (calls.length === 0) return <p className="fine">Answered without looking anything up.</p>;
  return (
    <ol className="steps">
      {calls.map((call, i) => (
        <li key={i} className={call.ok ? undefined : "up"}>
          <details>
            <summary>{describe(call)}</summary>
            <pre className="raw">{JSON.stringify({ args: call.args, result: call.result }, null, 2)}</pre>
          </details>
        </li>
      ))}
    </ol>
  );
}

type Json = Record<string, unknown>;

function describe(call: AgentToolCall): React.ReactNode {
  const args = (call.args ?? {}) as Json;
  const result = (call.result ?? {}) as Json;
  if (!call.ok || result.error) return `${call.tool} failed: ${String(result.error ?? "error")}`;
  switch (call.tool) {
    case "search_products": {
      const n = Array.isArray(result.results) ? result.results.length : 0;
      return `Searched products for “${String(args.query ?? "")}”: ${n} found`;
    }
    case "get_product": {
      const exposure = Array.isArray(result.commodity_exposure) ? (result.commodity_exposure as Json[]) : [];
      const parts = exposure.map((e) => `${Number(e.exposure_pct).toFixed(0)}% ${String(e.commodity)}`).join(", ");
      return (
        <>
          Opened <Link className="link" href={`/products/${String(result.code ?? args.code)}`}>{String(result.name ?? args.code)}</Link>
          {parts && `: ${parts}`}
        </>
      );
    }
    case "list_commodities":
      return "Listed the commodities we track";
    case "run_scenario": {
      const change = result.category_price_change_pct as number | null;
      return (
        <>
          Ran a price shock: <Link className="link" href={`/scenario?commodity=${String(args.commodity)}&shock=${Number(args.shock_pct)}`}>
            {String(args.commodity)} {Number(args.shock_pct) > 0 ? "+" : ""}{Number(args.shock_pct)}%
          </Link>
          {change !== null && change !== undefined ? ` → ${change > 0 ? "+" : ""}${change.toFixed(2)}% on the shelf` : " (exposure only)"}
        </>
      );
    }
    case "find_substitutes": {
      const n = Array.isArray(result.substitutes) ? result.substitutes.length : 0;
      return `Looked for alternatives with less ${String(args.commodity)}: ${n} found`;
    }
    default:
      return call.tool;
  }
}

function errorText(detail: unknown): string {
  if (typeof detail === "string") return `The assistant could not answer: ${detail}`;
  return "The assistant could not answer. Try again in a moment.";
}
