import Link from "next/link";
import { searchProducts, tagLabel } from "@/lib/api";
import SearchForm from "../search-form";

// Product search over the Open Food Facts Spain subset.
export default async function SearchPage(props: PageProps<"/search">) {
  const { q } = await props.searchParams;
  const query = typeof q === "string" ? q.trim() : "";
  const results = query.length >= 2 ? await searchProducts(query) : [];

  return (
    <main className="page">
      <section className="head">
        <h1>{query ? `Products matching “${query}”` : "Find a product"}</h1>
        <p className="lead">
          Open a product to see its commodity content, what a world price shock would do to its price, and alternatives
          with less exposure.
        </p>
        <SearchForm defaultValue={query} />
      </section>

      {query.length === 1 ? (
        <p className="empty">Type at least two letters.</p>
      ) : query && results.length === 0 ? (
        <p className="empty">
          Nothing found for &ldquo;{query}&rdquo;. Try the brand (Nocilla), a shorter word (galleta) or the Spanish name.
        </p>
      ) : query ? (
        <section className="panel">
          <div className="panel-head">
            <h3>{results.length} product{results.length === 1 ? "" : "s"}</h3>
            <span className="fine">From Open Food Facts, products sold in Spain</span>
          </div>
          <ul className="alt-list">
            {results.map((p) => (
              <li key={p.code}>
                <Link href={`/products/${p.code}`} className="alt-name">{p.name ?? p.code}</Link>
                <span className="sub">{[p.brands, tagLabel(p.category)].filter(Boolean).join(", ")}</span>
                <span className="alt-figures">
                  {p.nutriscore && <span className={`nutri nutri-${p.nutriscore}`} title="Nutri-Score">{p.nutriscore.toUpperCase()}</span>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <section className="stack">
          <h2>Popular searches</h2>
          <div className="row">
            {["nocilla", "nutella", "galletas", "café molido", "pan de molde", "chocolate negro", "aceite de girasol"].map((s) => (
              <Link key={s} className="pill" href={`/search?q=${encodeURIComponent(s)}`}>{s}</Link>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
