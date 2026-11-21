"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

// Line icons for the sidebar (20x20, drawn with the text colour).
const ICONS: Record<string, React.ReactNode> = {
  radar: <><circle cx="10" cy="10" r="7" /><circle cx="10" cy="10" r="3" /><path d="M10 10 15 5" /></>,
  shock: <path d="M3 14l4-4 3 3 7-7M13 6h4v4" />,
  products: <><path d="M4 7h12l-1 10H5z" /><path d="M7 7a3 3 0 0 1 6 0" /></>,
  risk: <><path d="M10 3c3 3 5 6 5 9a5 5 0 0 1-10 0c0-3 2-6 5-9z" /></>,
  copilot: <><path d="M5 15 15 5M12 4l4 4M4 12l4 4" /></>,
  ask: <path d="M4 5h12v8H9l-4 3v-3H4z" />,
};

// The main navigation in the sidebar, with the current section marked (aria-current).
// Every <Link> in the site has prefetch={false}: by default Next.js prefetches each visible link, and those bursts
// (30 product links on a results page) hit the account's 10-concurrent-Lambda limit and came back 503 (QA-13).
// `links` hold full paths with the language already in them, e.g. "/es/products".
export default function NavLinks({ links, label, home }: {
  links: { href: string; label: string; icon: string }[]; label: string; home: string;
}) {
  const pathname = usePathname();
  const under = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  // a product page belongs to "Products" (the search page)
  const current = (href: string) => (href === home ? pathname === home : under(href) || (href.endsWith("/search") && under(href.replace(/\/search$/, "/products"))));
  return (
    <nav className="navlinks" aria-label={label}>
      {links.map((l) => (
        <Link prefetch={false} key={l.href} href={l.href} aria-current={current(l.href) ? "page" : undefined}>
          <svg viewBox="0 0 20 20" aria-hidden="true">{ICONS[l.icon]}</svg>
          {l.label}
        </Link>
      ))}
    </nav>
  );
}
