// Plain HTML form: submitting goes to /search?q=..., no client JavaScript needed.
export default function SearchForm({ defaultValue = "" }: { defaultValue?: string }) {
  return (
    <form action="/search" className="searchbar" role="search">
      <input
        className="input"
        name="q"
        defaultValue={defaultValue}
        placeholder="Search a product or brand"
        minLength={2}
        required
        aria-label="Search products"
      />
      <button className="btn" type="submit">Search</button>
    </form>
  );
}
