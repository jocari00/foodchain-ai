import type { Metadata } from "next";
import { Archivo } from "next/font/google";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { dictionary, isLocale, LOCALES, path } from "@/lib/i18n";
import AuthLink from "./ui/auth-link";
import LangSwitch from "./ui/lang-switch";
import Ticker from "./ui/ticker";
import "../globals.css";

// One family, two jobs: Archivo's width axis gives condensed, heavy shelf-tag prices and normal-width reading text.
const archivo = Archivo({ subsets: ["latin"], axes: ["wdth"], variable: "--font-archivo" });

export function generateStaticParams() {
  return LOCALES.map((lang) => ({ lang }));
}

export async function generateMetadata(props: LayoutProps<"/[lang]">): Promise<Metadata> {
  const { lang } = await props.params;
  return {
    title: "FoodChain AI",
    description: isLocale(lang) ? dictionary(lang).meta.description : undefined,
  };
}

export default async function RootLayout(props: LayoutProps<"/[lang]">) {
  const { lang } = await props.params;
  if (!isLocale(lang)) notFound();
  const t = dictionary(lang);
  const links = [
    { href: "/", label: t.nav.radar },
    { href: "/scenario", label: t.nav.shocks },
    { href: "/search", label: t.nav.products },
    { href: "/risk", label: t.nav.risk },
    { href: "/copilot", label: t.nav.copilot },
    { href: "/chat", label: t.nav.ask },
  ];
  return (
    <html lang={lang} className={archivo.variable}>
      <body>
        <header className="topbar">
          <div className="shell topbar-inner">
            <Link href={path(lang, "/")} className="brand" aria-label={t.nav.home}>
              <span className="brand-mark" aria-hidden="true" />
              FoodChain AI
            </Link>
            <nav className="navlinks" aria-label={t.nav.main}>
              {links.map((l) => (
                <Link key={l.href} href={path(lang, l.href)}>{l.label}</Link>
              ))}
            </nav>
            <Suspense>
              <LangSwitch lang={lang} label={t.nav.language} />
            </Suspense>
            <Suspense>
              <AuthLink lang={lang} />
            </Suspense>
          </div>
          <div className="ticker">
            <div className="shell">
              <Suspense fallback={<div className="ticker-inner"><span className="tick">{t.ticker.loading}</span></div>}>
                <Ticker lang={lang} />
              </Suspense>
            </div>
          </div>
        </header>
        <div className="shell">{props.children}</div>
        <footer className="footer">
          <div className="shell spread">
            <span>{t.footer.sources}</span>
            <span>FoodChain AI, ESADE 2026</span>
          </div>
        </footer>
      </body>
    </html>
  );
}
