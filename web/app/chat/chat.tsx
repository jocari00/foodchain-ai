"use client";

import { useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { AgentReply, AgentToolCall, ChatTurn } from "@/lib/api";
import styles from "../page.module.css";

const EXAMPLES = [
  "What if cocoa rises 40%?",
  "¿Cuánto cacao tiene la Nocilla?",
  "Which products are most exposed to coffee prices?",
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
    const history: ChatTurn[] = messages
      .filter((m) => !m.error)
      .map(({ role, content }) => ({ role, content }));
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
      setMessages((m) => [...m, { role: "assistant", content: String(error), error: true }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {messages.length === 0 && (
        <p>
          Try:{" "}
          {EXAMPLES.map((q) => (
            <button key={q} type="button" className={styles.example} onClick={() => send(q)}>
              {q}
            </button>
          ))}
        </p>
      )}

      <ol className={styles.chat}>
        {messages.map((m, i) => (
          <li key={i} className={m.role === "user" ? styles.user : m.error ? styles.error : undefined}>
            {/* The agent answers in Markdown (bold numbers, tables); the user's text is shown as typed. */}
            <div className={m.role === "assistant" && !m.error ? `${styles.answer} ${styles.assistant}` : styles.answer}>
              {m.role === "assistant" && !m.error ? (
                <Markdown remarkPlugins={[remarkGfm]}>{m.content}</Markdown>
              ) : (
                m.content
              )}
            </div>
            {m.reply && <Trace reply={m.reply} />}
          </li>
        ))}
        {busy && <li className={styles.muted}>Thinking… (calling our models)</li>}
      </ol>

      <form
        className={styles.search}
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about a product or a commodity shock"
          maxLength={1000}
          aria-label="Your question"
        />
        <button type="submit" disabled={busy || !input.trim()}>
          Ask
        </button>
      </form>
    </>
  );
}

// Which tools the agent called for this answer, with their arguments; the raw result is one click away.
function Trace({ reply }: { reply: AgentReply }) {
  return (
    <details className={styles.muted}>
      <summary>
        {reply.tool_calls.length === 0
          ? "No tools used"
          : `Tools used: ${reply.tool_calls.map((c) => c.tool).join(", ")}`}
        {" · "}
        {reply.model}
        {reply.stopped === "step_limit" && " · stopped at the step limit"}
      </summary>
      <ul>
        {reply.tool_calls.map((call, i) => (
          <ToolCall key={i} call={call} />
        ))}
      </ul>
    </details>
  );
}

function ToolCall({ call }: { call: AgentToolCall }) {
  return (
    <li>
      <code>
        {call.tool}({call.args ? JSON.stringify(call.args) : "invalid arguments"})
      </code>{" "}
      {call.ok ? "✓" : "✗ error"}
      <pre className={styles.result}>{JSON.stringify(call.result, null, 2)}</pre>
    </li>
  );
}

function errorText(detail: unknown): string {
  if (typeof detail === "string") return detail;
  return "Something went wrong. Please try again.";
}
