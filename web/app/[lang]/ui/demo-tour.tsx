"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import type { Locale } from "@/lib/i18n";

// Guided demo tour for the presentation: a spotlight on the real page element, a big step card, and "Next" that walks
// the demo path across pages. Off unless the URL has ?tour=1, which always starts at step 1; it then stays on while you
// navigate, until "End tour".
// Nothing else on the site depends on it: delete this file and its one line in layout.tsx to remove it.

type Step = {
  path: string;                 // page the step lives on (without the language prefix)
  target: string | null;        // CSS selector of the element to spotlight; null = a centred card
  figure?: string;
  title: Record<Locale, string>;
  body: Record<Locale, string>;
};

const STEPS: Step[] = [
  { path: "/", target: null, figure: "52,604",
    title: { en: "From a cocoa crop in Ghana to your supermarket shelf", es: "De una cosecha de cacao en Ghana al lineal de tu súper" },
    body: { en: "FoodChain AI links Spanish supermarket products to the commodities inside them. Follow along.", es: "FoodChain AI relaciona los productos del súper con las materias primas que contienen. Síguenos." } },
  { path: "/", target: ".dash .panel", figure: "×5",
    title: { en: "World cocoa hit five times its 2021 price", es: "El cacao mundial llegó a 5 veces su precio de 2021" },
    body: { en: "The shelf followed slowly and much less: chocolate in Spain ended up 56% dearer.", es: "El lineal siguió despacio y mucho menos: el chocolate en España acabó un 56% más caro." } },
  { path: "/", target: ".market tbody tr:first-child", figure: "6,277",
    title: { en: "Cocoa is in 6,277 products", es: "El cacao está en 6.277 productos" },
    body: { en: "Every row opens a price-shock scenario for that commodity. Let's open cocoa.", es: "Cada fila abre un escenario de choque de precios. Abrimos el cacao." } },
  { path: "/scenario?commodity=cocoa&shock=40", target: ".scenario-controls", figure: "+40%",
    title: { en: "What if cocoa rises 40%?", es: "¿Y si el cacao sube un 40%?" },
    body: { en: "Pick a commodity and drag the shock. The whole page recalculates.", es: "Eliges materia prima y arrastras el choque. Toda la página se recalcula." } },
  { path: "/scenario?commodity=cocoa&shock=40", target: ".big-impact", figure: "+2.4%",
    title: { en: "+2.4% on Spanish shelves in 12 months", es: "+2,4% en los lineales en 12 meses" },
    body: { en: "Our pass-through model, trained on 2015–2023 and tested on the 2024 shock it never saw.", es: "Nuestro modelo de traslado de precios, entrenado con 2015–2023 y probado con el choque de 2024." } },
  { path: "/products/3017620420047", target: ".tag", figure: "+0.5%",
    title: { en: "One jar of Nutella: only +0.5%", es: "Un bote de Nutella: solo +0,5%" },
    body: { en: "Half the jar is sugar and just 7% is cocoa, so a cocoa shock barely moves its price.", es: "Medio bote es azúcar y solo un 7% cacao: un choque del cacao apenas mueve su precio." } },
  { path: "/products/3017620420047", target: ".cols > .panel:nth-child(2)", figure: "−30 pp",
    title: { en: "Same kind of product, less exposed", es: "El mismo tipo de producto, menos expuesto" },
    body: { en: "Alternatives with similar nutrition and much less of the commodity.", es: "Alternativas con nutrición parecida y mucha menos materia prima." } },
  { path: "/copilot?code=8410387012787", target: ".recipe", figure: "+12",
    title: { en: "The Copilot rewrites the recipe", es: "El Copilot reescribe la receta" },
    body: { en: "A genetic algorithm keeps every ingredient's function: +12 Nutri-Score points, 8 pp less wheat.", es: "Un algoritmo genético mantiene la función de cada ingrediente: +12 puntos Nutri-Score, 8 pp menos de trigo." } },
  { path: "/chat?q=%C2%BFQu%C3%A9%20pasa%20si%20el%20cacao%20sube%20un%2040%25%3F", target: ".chat-input", figure: "97%",
    title: { en: "Ask in plain language", es: "Pregunta con tus palabras" },
    body: { en: "An AI agent answers with our 9 models as tools and shows every lookup it made: 97% right on 30 test questions.", es: "Un agente de IA responde con nuestros 9 modelos como herramientas y enseña cada consulta: 97% de acierto en 30 preguntas." } },
  { path: "/chat?q=%C2%BFQu%C3%A9%20pasa%20si%20el%20cacao%20sube%20un%2040%25%3F", target: null, figure: "≈ $1.50",
    title: { en: "All serverless on AWS", es: "Todo sin servidores en AWS" },
    body: { en: "Lambda, S3, Step Functions, Fargate, SageMaker, Cognito and CloudWatch, for about $1.50 a month.", es: "Lambda, S3, Step Functions, Fargate, SageMaker, Cognito y CloudWatch, por unos 1,50 $ al mes." } },
];

const KEY = "fc-demo-tour";
// "52,604" / "+2.4%" are written in English; Spanish swaps the separators (52.604, +2,4%).
const figure = (f: string, lang: Locale) =>
  lang === "es" ? f.replace(/(\d)\.(\d)/g, "$1§$2").replace(/(\d),(\d{3})/g, "$1.$2").replace(/§/g, ",") : f;
const pagePath = (p: string) => p.split("?")[0];

export default function DemoTour({ lang }: { lang: Locale }) {
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const [step, setStep] = useState<number | null>(null);
  const [rect, setRect] = useState<DOMRect | null>(null);

  // On with ?tour=1; remembered for this tab so the tour survives page changes.
  useEffect(() => {
    let saved: string | null = null;
    try { saved = sessionStorage.getItem(KEY); } catch {}
    // ?tour=1 always starts at step 1 (a fresh rehearsal or the real thing); later pages resume from the saved step.
    const wanted = search.get("tour") === "1" ? 0 : saved !== null ? Number(saved) : null;
    if (wanted === null) return;
    const id = requestAnimationFrame(() => setStep(wanted));  // after hydration: the server renders no tour
    return () => cancelAnimationFrame(id);
  }, [search]);

  useEffect(() => {
    if (step === null) return;
    try { sessionStorage.setItem(KEY, String(step)); } catch {}
  }, [step]);

  const current = step === null ? null : STEPS[step];
  const here = pathname.replace(/^\/(en|es)/, "") || "/";
  const onPage = current ? pagePath(current.path) === here : false;

  // Follow the target element (pages render data and scroll), then bring it into view once.
  useEffect(() => {
    if (!current || !onPage || !current.target) return;  // go() already cleared the previous spotlight
    let scrolled = false;
    const id = window.setInterval(() => {
      const el = document.querySelector(current.target!);
      if (!el) return;
      if (!scrolled) { el.scrollIntoView({ block: "center", behavior: "smooth" }); scrolled = true; }
      setRect(el.getBoundingClientRect());
    }, 120);
    return () => window.clearInterval(id);
  }, [current, onPage]);

  const end = useCallback(() => {
    try { sessionStorage.removeItem(KEY); } catch {}
    setStep(null);
  }, []);

  const go = useCallback((next: number) => {
    if (next >= STEPS.length) { end(); return; }
    const target = STEPS[Math.max(0, next)];
    setRect(null);
    setStep(Math.max(0, next));
    if (pagePath(target.path) !== here) router.push(`/${lang}${target.path === "/" ? "" : target.path}`, { scroll: false });
  }, [end, here, lang, router]);

  useEffect(() => {
    if (step === null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") go(step + 1);
      else if (e.key === "ArrowLeft") go(step - 1);
      else if (e.key === "Escape") end();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [step, go, end]);

  if (step === null || !current) return null;

  const pad = 8;
  const spot = rect && onPage
    ? { top: rect.top - pad, left: rect.left - pad, width: rect.width + pad * 2, height: rect.height + pad * 2 }
    : null;
  const last = step === STEPS.length - 1;
  const t = lang === "es"
    ? { next: last ? "Terminar" : "Siguiente", back: "Atrás", end: "Salir del tour", of: "de" }
    : { next: last ? "Finish" : "Next", back: "Back", end: "End tour", of: "of" };

  return (
    <div className="tour" role="dialog" aria-live="polite" aria-label={current.title[lang]}>
      {spot ? <div className="tour-spot" style={spot} /> : <div className="tour-dim" />}
      <div className={`tour-card${spot ? "" : " tour-card-center"}`} key={step}>
        <div className="tour-progress"><span style={{ width: `${((step + 1) / STEPS.length) * 100}%` }} /></div>
        <div className="tour-head">
          <span className="tour-count">{step + 1} {t.of} {STEPS.length}</span>
          <button type="button" className="tour-x" onClick={end} aria-label={t.end}>✕</button>
        </div>
        {current.figure && <div className="tour-figure">{figure(current.figure, lang)}</div>}
        <h2 className="tour-title">{current.title[lang]}</h2>
        <p className="tour-body">{current.body[lang]}</p>
        <div className="tour-actions">
          <button type="button" className="btn btn-quiet" onClick={() => go(step - 1)} disabled={step === 0}>{t.back}</button>
          <button type="button" className="btn" onClick={() => go(step + 1)}>{t.next} →</button>
        </div>
      </div>
    </div>
  );
}
