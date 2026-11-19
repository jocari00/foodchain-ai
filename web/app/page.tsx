import Link from "next/link";
import { connection } from "next/server";
import { Suspense } from "react";
import { API_URL } from "@/lib/api";
import SearchForm from "./search-form";
import styles from "./page.module.css";

// Returns the API's greeting, or an error message if the API is down.
async function fetchHello(): Promise<{ ok: boolean; message: string }> {
  try {
    const response = await fetch(`${API_URL}/hello`, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data: { message: string } = await response.json();
    return { ok: true, message: data.message };
  } catch (error) {
    return { ok: false, message: String(error) };
  }
}

async function ApiStatus() {
  // Check the API on every request, not once at build time.
  await connection();
  const result = await fetchHello();

  if (result.ok) {
    return <p className={styles.ok}>✅ {result.message}</p>;
  }
  return (
    <p className={styles.error}>
      ❌ Could not reach the API at <code>{API_URL}</code> ({result.message})
    </p>
  );
}

export default function Home() {
  return (
    <main className={styles.main}>
      <h1>FoodChain AI</h1>
      <p>
        Which supermarket products are exposed to global commodity shocks?
      </p>
      <SearchForm />
      <p>
        Or run a scenario: <Link href="/scenario?commodity=cocoa&shock=40">what if cocoa rises 40%?</Link>
      </p>
      <p>
        Or <Link href="/chat">ask the FoodChain AI assistant</Link> in plain language.
      </p>
      <Suspense fallback={<p>Checking API…</p>}>
        <ApiStatus />
      </Suspense>
    </main>
  );
}
