import type { Metadata } from "next";
import { Archivo } from "next/font/google";
import Link from "next/link";
import { Suspense } from "react";
import Ticker from "./ui/ticker";
import "./globals.css";

// One family, two jobs: Archivo's width axis gives condensed, heavy shelf-tag prices and normal-width reading text.
const archivo = Archivo({ subsets: ["latin"], axes: ["wdth"], variable: "--font-archivo" });

export const metadata: Metadata = {
  title: "FoodChain AI",
  description: "How world commodity prices reach supermarket shelves in Spain, product by product.",
};

const LINKS = [
  { href: "/", label: "Radar" },
  { href: "/scenario", label: "Price shocks" },
  { href: "/search", label: "Products" },
  { href: "/risk", label: "Harvest risk" },
  { href: "/copilot", label: "Reformulate" },
  { href: "/chat", label: "Ask" },
];

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={archivo.variable}>
      <body>
        <header className="topbar">
          <div className="shell topbar-inner">
            <Link href="/" className="brand" aria-label="FoodChain AI home">
              <span className="brand-mark" aria-hidden="true" />
              FoodChain AI
            </Link>
            <nav className="navlinks" aria-label="Main">
              {LINKS.map((l) => (
                <Link key={l.href} href={l.href}>{l.label}</Link>
              ))}
            </nav>
          </div>
          <div className="ticker">
            <div className="shell">
              <Suspense fallback={<div className="ticker-inner"><span className="tick">Loading world prices</span></div>}>
                <Ticker />
              </Suspense>
            </div>
          </div>
        </header>
        <div className="shell">{children}</div>
        <footer className="footer">
          <div className="shell spread">
            <span>
              World prices: World Bank Pink Sheet, in euros. Shelf prices: Eurostat HICP for Spain. Products: Open Food
              Facts. Estimates, not forecasts.
            </span>
            <span>FoodChain AI, ESADE 2026</span>
          </div>
        </footer>
      </body>
    </html>
  );
}
