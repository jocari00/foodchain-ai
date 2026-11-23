"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { AgentReply, AgentToolCall, ChatTurn } from "@/lib/api";
import { commodityName, dictionary, path, type Dictionary, type Locale } from "@/lib/i18n";

type T = Dictionary["chat"];


type Message = ChatTurn & { reply?: AgentReply; error?: boolean };

export default function Chat({ lang, initial = "" }: { lang: Locale; initial?: string }) {
  // Read the dictionary here: its message functions can't be passed from a Server Component as props.
  const t = dictionary(lang).chat;
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState(initial);
  const [busy, setBusy] = useState(false);
  const last = useRef<HTMLLIElement>(null);
  // Bring each new message (and the "thinking" line) into view, so a long answer doesn't land below the fold (QA-64).
  useEffect(() => { last.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [messages.length, busy]);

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
      const data = await response.json().catch(() => null); // a gateway timeout answers HTML, not JSON (QA5-1)
      if (!data) {
        setMessages((m) => [...m, { role: "assistant", content: t.tooLong, error: true }]);
        return;
      }
      const answer: Message = response.ok
        ? { role: "assistant", content: data.answer, reply: data }
        : { role: "assistant", content: errorText(data.detail, t), error: true };
      setMessages((m) => [...m, answer]);
    } catch (error) {
      setMessages((m) => [...m, { role: "assistant", content: t.unreachable(String(error)), error: true }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="chat">
      {messages.length === 0 && (
        <div className="stack">
          <p className="small muted">{t.start}</p>
          <div className="row">
            {t.examples.map((q) => (
              <button key={q} type="button" className="btn btn-quiet" onClick={() => send(q)}>{q}</button>
            ))}
          </div>
        </div>
      )}

      <ol className="chat-log" aria-live="polite">
        {messages.map((m, i) => (
          <li key={i} ref={i === messages.length - 1 && !busy ? last : undefined}
              className={`chat-msg chat-${m.role}${m.error ? " chat-error" : ""}`}>
            {m.role === "assistant" && m.reply && <Steps calls={m.reply.tool_calls} t={t} lang={lang} />}
            <div className="prose">
              {/* The agent answers in Markdown (bold numbers, tables); the user's text is shown as typed. */}
              {m.role === "assistant" && !m.error ? <Markdown remarkPlugins={[remarkGfm]} components={{
                a: (props) => <a {...props} target="_blank" rel="noopener noreferrer" />,
                table: (props) => <div className="table-wrap"><table {...props} /></div>,
              }}>{m.content}</Markdown> : m.content}
            </div>
            {/* the model id stays in the API response and the logs, not under every answer (QA2-12) */}
            {m.reply?.stopped === "step_limit" && <p className="fine">{t.stepLimit.replace(/^, /, "")}</p>}
          </li>
        ))}
        {busy && <li ref={last} className="chat-msg chat-assistant muted">{t.thinking}</li>}
      </ol>

      <form className="searchbar chat-input" onSubmit={(e) => { e.preventDefault(); send(input); }}>
        <textarea
          className="input chat-textarea"
          rows={1}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }}
          placeholder={t.placeholder}
          maxLength={1000}
          aria-label={t.label}
        />
        <button className="btn" type="submit" disabled={busy || !input.trim()}>{t.ask}</button>
      </form>
    </div>
  );
}

// What the assistant looked up before answering, one readable line per tool call; raw data one click away.
function Steps({ calls, t, lang }: { calls: AgentToolCall[]; t: T; lang: Locale }) {
  if (calls.length === 0) return <p className="fine">{t.noTools}</p>;
  return (
    <ol className="steps">
      {calls.map((call, i) => (
        <li key={i} className={call.ok ? undefined : "up"}>
          <span>{describe(call, t, lang)}</span>{" "}
          <details className="raw-toggle">
            <summary>{t.raw}</summary>
            <pre className="raw">{JSON.stringify({ args: call.args, result: call.result }, null, 2)}</pre>
          </details>
        </li>
      ))}
    </ol>
  );
}

type Json = Record<string, unknown>;

function describe(call: AgentToolCall, t: T, lang: Locale): React.ReactNode {
  const args = (call.args ?? {}) as Json;
  const result = (call.result ?? {}) as Json;
  if (!call.ok || result.error) return t.failed(call.tool, String(result.error ?? "error"));
  switch (call.tool) {
    case "search_products": {
      const n = Array.isArray(result.results) ? result.results.length : 0;
      return t.searched(String(args.query ?? ""), n);
    }
    case "get_product": {
      const exposure = Array.isArray(result.commodity_exposure) ? (result.commodity_exposure as Json[]) : [];
      const parts = exposure.map((e) => `${Number(e.exposure_pct).toFixed(0)}% ${commodityName(lang, String(e.commodity), String(e.commodity).replaceAll("_", " ")).toLowerCase()}`).join(", ");
      return (
        <>
          {t.opened} <Link prefetch={false} className="link" href={path(lang, `/products/${String(result.code ?? args.code)}`)}>{String(result.name ?? args.code)}</Link>
          {parts && `: ${parts}`}
        </>
      );
    }
    case "list_commodities":
      return t.listed;
    case "run_scenario": {
      const change = result.category_price_change_pct as number | null;
      const shock = Number(args.shock_pct);
      const name = commodityName(lang, String(args.commodity), String(args.commodity).replaceAll("_", " "));
      if (shock === 0) {
        // No shock: the agent used the scenario tool only to list the most exposed products.
        return (
          <>
            {t.mostExposed} <Link prefetch={false} target="_blank" className="link" href={path(lang, `/scenario?commodity=${String(args.commodity)}`)}>{name.toLowerCase()}</Link>
          </>
        );
      }
      return (
        <>
          {t.ranShock} <Link prefetch={false} target="_blank" className="link" href={path(lang, `/scenario?commodity=${String(args.commodity)}&shock=${shock}`)}>
            {name.toLowerCase()} {shock > 0 ? "+" : ""}{shock.toLocaleString(lang)}%
          </Link>
          {change !== null && change !== undefined ? t.onShelf(`${change > 0 ? "+" : ""}${change.toLocaleString(lang, { maximumFractionDigits: 2 })}%`) : t.exposureOnly}
        </>
      );
    }
    case "find_substitutes": {
      const n = Array.isArray(result.substitutes) ? result.substitutes.length : 0;
      return t.alternatives(commodityName(lang, String(args.commodity), String(args.commodity).replaceAll("_", " ")).toLowerCase(), n);
    }
    case "similar_flavor":
      return t.flavour(String(args.ingredient ?? args.name ?? ""));
    case "harvest_risk":
      return (
        <Link prefetch={false} target="_blank" className="link" href={path(lang, "/risk")}>
          {t.harvest(commodityName(lang, String(args.commodity), String(args.commodity).replaceAll("_", " ")).toLowerCase())}
        </Link>
      );
    case "ingredient_functions":
      return t.functions(Array.isArray(args.ingredients) ? args.ingredients.length : 0);
    case "reformulate":
      return (
        <>
          {t.reformulated} <Link prefetch={false} target="_blank" className="link" href={path(lang, `/copilot?code=${String(args.code)}`)}>{String(result.product ?? args.code)}</Link>
        </>
      );
    default:
      return call.tool;
  }
}

function errorText(detail: unknown, t: T): string {
  if (typeof detail === "string") return t.error(detail);
  return t.errorGeneric;
}
