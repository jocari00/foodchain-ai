import Chat from "./chat";

// Ask the agent (C10) in plain language. It answers by calling our models as tools; each answer lists what it
// looked up, so every number can be traced back to a model.
export default function ChatPage() {
  return (
    <main className="page">
      <section className="head">
        <h1>Ask about any product or price shock.</h1>
        <p className="lead">
          The assistant answers with our models: product search, commodity content, price scenarios and alternatives.
          It lists every lookup it made, and says so when a price estimate isn&rsquo;t reliable. It doesn&rsquo;t forecast
          world prices.
        </p>
      </section>
      <Chat />
    </main>
  );
}
