import { asLocale, dictionary } from "@/lib/i18n";
import Chat from "./chat";

// Ask the agent (C10) in plain language. It answers by calling our models as tools; each answer lists what it
// looked up, so every number can be traced back to a model.
export default async function ChatPage(props: PageProps<"/[lang]/chat">) {
  const lang = asLocale((await props.params).lang);
  const t = dictionary(lang).chat;
  const q = (await props.searchParams).q; // ?q=… from the Radar's "Ask" panel: typed in, not sent (QA-20)
  return (
    <main className="page">
      <section className="head">
        <h1>{t.title}</h1>
        <p className="lead">{t.lead}</p>
      </section>
      <Chat lang={lang} initial={typeof q === "string" ? q.slice(0, 1000) : ""} />
    </main>
  );
}
