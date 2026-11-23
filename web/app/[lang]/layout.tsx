import type { Metadata } from "next";
import { Archivo, IBM_Plex_Mono } from "next/font/google";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { dictionary, isLocale, LOCALES, path } from "@/lib/i18n";
import AuthLink from "./ui/auth-link";
import LangSwitch from "./ui/lang-switch";
import DemoTour from "./ui/demo-tour";
import HeaderSearch from "./ui/header-search";
import NavLinks from "./ui/nav-links";
import Ticker from "./ui/ticker";
import "../globals.css";

// Archivo for reading text and headings.
const archivo = Archivo({ subsets: ["latin"], axes: ["wdth"], variable: "--font-archivo" });
// Figures in the "terminal" skin.
const plexMono = IBM_Plex_Mono({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-mono" });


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
    { href: "/", label: t.nav.radar, icon: "radar" },
    { href: "/scenario", label: t.nav.shocks, icon: "shock" },
    { href: "/search", label: t.nav.products, icon: "products" },
    { href: "/risk", label: t.nav.risk, icon: "risk" },
    { href: "/copilot", label: t.nav.copilot, icon: "copilot" },
    { href: "/chat", label: t.nav.ask, icon: "ask" },
  ] as const;
  return (
    <html lang={lang} className={`${archivo.variable} ${plexMono.variable}`}>
      <body>
        {/* App shell: a fixed sidebar with the sections, a header with global search and live world prices, the page. */}
        <div className="app">
          <aside className="sidebar">
            <Link prefetch={false} href={path(lang, "/")} className="brand" aria-label={t.nav.home}>
              <span className="brand-mark" aria-hidden="true" />
              FoodChain AI
            </Link>
            <NavLinks links={links.map((l) => ({ href: path(lang, l.href), label: l.label, icon: l.icon }))} label={t.nav.main} home={path(lang, "/")} />
            <div className="sidebar-foot">
              <Suspense>
                <LangSwitch lang={lang} label={t.nav.language} />
              </Suspense>
              <Suspense>
                <AuthLink lang={lang} />
              </Suspense>
            </div>
          </aside>
          <div className="main">
            <header className="appbar">
              <Suspense>
                <HeaderSearch action={path(lang, "/search")} placeholder={t.search.placeholder} label={t.search.label} />
              </Suspense>
              <Suspense fallback={<div className="ticker-inner"><span className="tick">{t.ticker.loading}</span></div>}>
                <Ticker lang={lang} />
              </Suspense>
            </header>
            <div className="content">{props.children}</div>
            <Suspense><DemoTour lang={lang} /></Suspense>  {/* only with ?tour=1, for the presentation */}
            <footer className="footer">
              <span>{t.footer.sources}</span>
              <span>FoodChain AI, ESADE 2026</span>
            </footer>
          </div>
        </div>
      </body>
    </html>
  );
}
