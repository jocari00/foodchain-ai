"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { LOCALES, type Locale } from "@/lib/i18n";

// EN | ES in the top bar: the same page and query in the other language.
export default function LangSwitch({ lang, label }: { lang: Locale; label: string }) {
  const pathname = usePathname();
  const query = useSearchParams().toString();
  return (
    <nav className="lang-switch" aria-label={label}>
      {LOCALES.map((l) => {
        const to = pathname.replace(/^\/(en|es)(?=\/|$)/, `/${l}`) + (query ? `?${query}` : "");
        return (
          <Link prefetch={false} key={l} href={to} hrefLang={l} aria-current={l === lang ? "true" : undefined}>
            {l.toUpperCase()}
          </Link>
        );
      })}
    </nav>
  );
}
