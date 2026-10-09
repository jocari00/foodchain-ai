import styles from "./page.module.css";

// Plain HTML form: submitting goes to /search?q=..., no client JavaScript needed.
export default function SearchForm({ defaultValue = "" }: { defaultValue?: string }) {
  return (
    <form action="/search" className={styles.search}>
      <input
        name="q"
        defaultValue={defaultValue}
        placeholder="Search products, e.g. nocilla, galletas, café"
        minLength={2}
        required
        aria-label="Search products"
      />
      <button type="submit">Search</button>
    </form>
  );
}
