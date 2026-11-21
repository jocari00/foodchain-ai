import Link from "next/link";
import { dictionary, path, type Locale } from "@/lib/i18n";

// "This page doesn't exist" inside the app shell, in the page's language: used for unknown products (QA-1).
// (URLs that match no page at all get app/global-not-found.tsx instead.)
export default function NotFoundView({ lang }: { lang: Locale }) {
  const t = dictionary(lang).notFound;
  return (
    <main className="page">
      <section className="head">
        <h1>{t.title}</h1>
        <p className="lead">{t.body}</p>
        <div className="row">
          <Link prefetch={false} className="btn" href={path(lang, "/search")}>{t.search}</Link>
          <Link prefetch={false} className="btn btn-quiet" href={path(lang, "/")}>{t.home}</Link>
        </div>
      </section>
    </main>
  );
}
