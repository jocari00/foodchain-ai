import { asLocale, dictionary } from "@/lib/i18n";
import Chat from "./chat";

// Ask the agent (C10) in plain language. It answers by calling our models as tools; each answer lists what it
// looked up, so every number can be traced back to a model.
export default async function ChatPage(props: PageProps<"/[lang]/chat">) {
  const lang = asLocale((await props.params).lang);
  const t = dictionary(lang).chat;
  return (
    <main className="page">
      <section className="head">
        <h1>{t.title}</h1>
        <p className="lead">{t.lead}</p>
      </section>
      <Chat lang={lang} t={t} />
    </main>
  );
}
