import { path, type Dictionary, type Locale } from "@/lib/i18n";

// Plain HTML form: submitting goes to /{lang}/search?q=..., no client JavaScript needed.
export default function SearchForm({ lang, t, defaultValue = "" }: { lang: Locale; t: Dictionary; defaultValue?: string }) {
  return (
    <form action={path(lang, "/search")} className="searchbar" role="search">
      <input
        className="input"
        name="q"
        defaultValue={defaultValue}
        placeholder={t.search.placeholder}
        minLength={2}
        required
        aria-label={t.search.label}
      />
      <button className="btn" type="submit">{t.search.button}</button>
    </form>
  );
}
