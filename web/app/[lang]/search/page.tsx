import Link from "next/link";
import { searchProducts } from "@/lib/api";
import { asLocale, dictionary, path } from "@/lib/i18n";
import SearchForm from "../search-form";

const SEARCH_LIMIT = 30; // web/lib/api.ts asks the API for at most 30 results (QA-41)

// Product search over the Open Food Facts Spain subset; names and categories come in the page's language.
export default async function SearchPage(props: PageProps<"/[lang]/search">) {
  const lang = asLocale((await props.params).lang);
  const dict = dictionary(lang);
  const t = dict.search;
  const { q } = await props.searchParams;
  const query = typeof q === "string" ? q.trim() : "";
  const results = query.length >= 2 ? await searchProducts(query, lang) : [];

  return (
    <main className="page">
      <section className="head">
        <h1>{query ? t.titleQuery(query) : t.title}</h1>
        <p className="lead">{t.lead}</p>
        <SearchForm lang={lang} t={dict} defaultValue={query} />
      </section>

      {query.length === 1 ? (
        <p className="empty">{t.tooShort}</p>
      ) : query && results.length === 0 ? (
        <p className="empty">{t.none(query)}</p>
      ) : query ? (
        <section className="panel">
          <div className="panel-head">
            <h3>{t.count(results.length, results.length >= SEARCH_LIMIT)}</h3>
            <span className="fine">{t.source}</span>
          </div>
          <ul className="alt-list">
            {results.map((p) => (
              <li key={p.code}>
                <Link prefetch={false} href={path(lang, `/products/${p.code}`)} className="alt-name">{p.name ?? p.code}</Link>
                <span className="sub">{[p.brands, p.category, dict.product.barcode(p.code)].filter(Boolean).join(" · ")}</span>
                <span className="alt-figures">
                  {p.nutriscore && <span className={`nutri nutri-${p.nutriscore}`} title="Nutri-Score">{p.nutriscore.toUpperCase()}</span>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <section className="stack">
          <h2>{t.popular}</h2>
          <div className="row">
            {["nocilla", "nutella", "galletas", "café molido", "pan de molde", "chocolate negro", "aceite de girasol"].map((s) => (
              <Link prefetch={false} key={s} className="pill" href={path(lang, `/search?q=${encodeURIComponent(s)}`)}>{s}</Link>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
