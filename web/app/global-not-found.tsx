import type { Metadata } from "next";
import Link from "next/link";
import { Archivo, IBM_Plex_Mono } from "next/font/google";
import "./globals.css";

// 404 for any URL that matches no page and for unknown products (QA-1). Next renders it without our layout and without
// the URL's language, so it says the same thing in English and Spanish and links back to both.
const archivo = Archivo({ subsets: ["latin"], axes: ["wdth"], variable: "--font-archivo" });
const plexMono = IBM_Plex_Mono({ subsets: ["latin"], weight: ["400", "500", "600"], variable: "--font-mono" });

export const metadata: Metadata = { title: "404 · FoodChain AI" };

export default function GlobalNotFound() {
  return (
    <html lang="en" className={`${archivo.variable} ${plexMono.variable}`}>
      <body>
        <main className="content page" style={{ maxWidth: 720, margin: "0 auto" }}>
          <span className="brand"><span className="brand-mark" aria-hidden="true" />FoodChain AI</span>
          <section className="panel">
            <div className="panel-head"><h3>404</h3></div>
            <div className="stack">
              <h1>This page doesn&apos;t exist.</h1>
              <p className="lead">The link may be wrong, or the product isn&apos;t in our Open Food Facts data for Spain.</p>
              <div className="row">
                <Link prefetch={false} className="btn" href="/en/search">Search products</Link>
                <Link prefetch={false} className="btn btn-quiet" href="/en">Back to the Radar</Link>
              </div>
            </div>
            <div className="stack" lang="es">
              <h1>Esta página no existe.</h1>
              <p className="lead">Puede que el enlace esté mal o que el producto no esté en nuestros datos de Open Food Facts para España.</p>
              <div className="row">
                <Link prefetch={false} className="btn" href="/es/search">Buscar productos</Link>
                <Link prefetch={false} className="btn btn-quiet" href="/es">Volver al Radar</Link>
              </div>
            </div>
          </section>
        </main>
      </body>
    </html>
  );
}
