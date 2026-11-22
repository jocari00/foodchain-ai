"use client";

import { usePathname, useSearchParams } from "next/navigation";

// Global product search in the header. On the results page it keeps the query you searched for (QA-21).
export default function HeaderSearch({ action, placeholder, label }: { action: string; placeholder: string; label: string }) {
  const onResults = usePathname() === action;
  const q = useSearchParams().get("q") ?? "";
  return (
    <form action={action} className="appbar-search" role="search">
      <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5" /><path d="m13 13 4 4" /></svg>
      <input key={onResults ? q : ""} name="q" defaultValue={onResults ? q : ""} placeholder={placeholder} minLength={2} required aria-label={label} />
    </form>
  );
}
