"use client";

import { useParams } from "next/navigation";
import { dictionary, isLocale } from "@/lib/i18n";

// Shown instead of a server error when a page can't load its data, usually because the API is waking up (Lambda
// cold start, ~30 s) or not answering. "Try again" re-renders the page.
export default function PageError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const { lang } = useParams<{ lang: string }>();
  const t = dictionary(isLocale(lang) ? lang : "en").error;
  return (
    <main className="page">
      <section className="head">
        <h1>{t.title}</h1>
        <p className="lead">{t.body}</p>
        <div className="row">
          <button type="button" className="btn" onClick={() => reset()}>{t.retry}</button>
        </div>
      </section>
    </main>
  );
}
