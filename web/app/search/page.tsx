import Link from "next/link";
import { searchProducts, tagLabel } from "@/lib/api";
import SearchForm from "../search-form";
import styles from "../page.module.css";

export default async function SearchPage(props: PageProps<"/search">) {
  const { q } = await props.searchParams;
  const query = typeof q === "string" ? q.trim() : "";
  const results = query.length >= 2 ? await searchProducts(query) : [];

  return (
    <main className={styles.main}>
      <Link href="/">← FoodChain AI</Link>
      <SearchForm defaultValue={query} />
      {query.length < 2 ? (
        <p>Type at least 2 characters.</p>
      ) : results.length === 0 ? (
        <p>No products found for “{query}”.</p>
      ) : (
        <>
          <p className={styles.muted}>
            {results.length} result{results.length === 1 ? "" : "s"} for “{query}”
          </p>
          <ul className={styles.results}>
            {results.map((p) => (
              <li key={p.code}>
                <Link href={`/products/${p.code}`}>{p.name ?? p.code}</Link>
                <span className={styles.muted}>
                  {[p.brands, tagLabel(p.category)].filter(Boolean).join(" · ")}
                </span>
                {p.nutriscore && <span className={styles.badge}>Nutri-Score {p.nutriscore.toUpperCase()}</span>}
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
