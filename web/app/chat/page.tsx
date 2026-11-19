import Link from "next/link";
import Chat from "./chat";
import styles from "../page.module.css";

// Ask the agent (C10) in plain language. It answers by calling our models as tools; each answer shows
// which tools it used, so every number can be traced back to a model.
export default function ChatPage() {
  return (
    <main className={styles.main}>
      <Link href="/">← FoodChain AI</Link>
      <h1>Ask FoodChain AI</h1>
      <p className={styles.muted}>
        Answers come from our models (product search, commodity exposure, price scenarios). The assistant
        does not forecast commodity prices and says so when a price estimate is not reliable.
      </p>
      <Chat />
    </main>
  );
}
