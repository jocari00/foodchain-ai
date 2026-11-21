import Link from "next/link";
import { count, getBacktest, getCommodities, monthLabel, pct, runScenario } from "@/lib/api";
import { asLocale, backtestVerdict, commodityName, dictionary, path } from "@/lib/i18n";
import { Legend, LineChart } from "../ui/charts";
import ScenarioControls from "./controls";

// True when some month of the path sits on the other side of zero from where it ends, or the path turns back after its
// peak by more than half a point (QA-24): the lag estimates are noisy, and the page says so instead of hiding it.
function againstTheEnd(path: number[]): boolean {
  const end = path[path.length - 1];
  if (!end) return false;
  const peak = end > 0 ? Math.max(...path) : Math.min(...path);
  return path.some((v) => Math.sign(v) === -Math.sign(end) && Math.abs(v) > 0.05) || Math.abs(peak - end) > 0.5;
}

const ALIASES: Record<string, string> = {
  cocoa: "cocoa", cacao: "cocoa", coffee: "coffee", cafe: "coffee", sugar: "sugar", azucar: "sugar",
  wheat: "wheat", trigo: "wheat", sunflower_oil: "sunflower_oil", "sunflower oil": "sunflower_oil",
  "aceite de girasol": "sunflower_oil", girasol: "sunflower_oil",
};
const KNOWN = new Set(Object.values(ALIASES));

// "up" (red) for a rise, "down" (green) for a fall, nothing for no change or a missing value (QA-27).
const direction = (v: number | null | undefined) => (v == null || v === 0 ? "" : v > 0 ? "up" : "down");

// "What if cocoa rises 40%?": the category's shelf-price path over 12 months (C5), how the model did on the
// 2024–2026 months it never saw (backtest), and the products that contain the most of the commodity.
export default async function ScenarioPage(props: PageProps<"/[lang]/scenario">) {
  const lang = asLocale((await props.params).lang);
  const t = dictionary(lang).scenario;
  const params = await props.searchParams;
  const asked = typeof params.commodity === "string" ? params.commodity : "cocoa";
  // Spanish names and spellings people type ("azucar", "café") open the same page; anything unknown shows cocoa,
  // with a note, so the headline and the page never disagree (QA-29).
  const key = asked.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const commodity = Object.hasOwn(ALIASES, key) ? ALIASES[key] : asked;
  const shockParam = typeof params.shock === "string" ? Number(params.shock) : 40;
  // The slider's range: a URL can't ask for a shock the slider can't show (QA-23).
  const shock = Number.isFinite(shockParam) ? Math.min(Math.max(Math.round(shockParam), -50), 150) : 40;
  const shown = KNOWN.has(commodity) ? commodity : "cocoa";
  const [commodities, result, backtest] = await Promise.all([
    getCommodities(), runScenario(shown, shock, lang), getBacktest(shown),
  ]);
  const name = result ? commodityName(lang, shown, result.name) : shown;
  const lower = name.toLowerCase();
  const color = `var(--${shown})`;
  const impactPath = result?.category.impact_path_pct;
  const maxExposure = Math.max(1, ...(result?.products.map((p) => p.exposure_pct) ?? [1]));

  return (
    <main className="page">
      <ScenarioControls key={`${shown}-${shock}`} commodities={commodities.map((c) => ({ id: c.id, name: commodityName(lang, c.id, c.name) }))}
        commodity={shown} shock={shock} lang={lang} priceModel={result?.category.impact_pct != null} />
      {shown !== commodity && <p className="note">{t.unknown(asked)}</p>}

      {!result ? (
        <p className="empty">{t.unknown(asked)}</p>
      ) : (
        <>
          <section className="split">
            <div className="panel">
              <div className="panel-head">
                <h3>{t.inSpain(result.category.label)}</h3>
                <span className="fine">Eurostat {result.category.retail_index}</span>
              </div>
              {result.category.impact_pct !== null && impactPath ? (
                <>
                  <div className="stack" style={{ gap: 4 }}>
                    <span className={`big-impact ${direction(result.category.impact_pct)}`}>
                      {pct(result.category.impact_pct, lang)}
                    </span>
                    <span className="muted">{t.impact(result.horizon_months, shock >= 0 ? t.rise : t.fall, Math.abs(shock))}</span>
                  </div>
                  <LineChart
                    height={200}
                    baseline={0}
                    format={(v) => pct(v, lang)}
                    xLabelEvery={3}
                    series={[{
                      name: t.pathName,
                      color,
                      points: impactPath.map((v, i) => ({ x: i === 0 ? t.now : `+${i}m`, y: v })),
                    }]}
                  />
                  {againstTheEnd(impactPath) && <p className="fine">{t.pathNote}</p>}
                  <p className="fine">{t.typical(lower, (result.category.typical_exposure_pct ?? 0).toLocaleString(lang, { maximumFractionDigits: 1 }))}</p>
                </>
              ) : (
                <div className="note">{t.unreliable(lower)}</div>
              )}
            </div>

            <div className="panel">
              <div className="panel-head">
                <h3>{t.backtestTitle}</h3>
                {backtest && backtest.months.length > 0 && <span className="fine">{t.backtestRange(monthLabel(backtest.months[backtest.months.length - 1].date, false, lang))}</span>}
              </div>
              {backtest && backtest.months.length > 1 ? (
                <>
                  <LineChart
                    height={230}
                    baseline={100}
                    format={(v) => v.toFixed(0)}
                    series={[
                      { name: t.worldPrice(lower), color, points: backtest.months.map((m) => ({ x: monthLabel(m.date, true, lang), y: m.world })) },
                      { name: t.shelfActual, color: "var(--shelf)", points: backtest.months.map((m) => ({ x: monthLabel(m.date, true, lang), y: m.actual })) },
                      { name: t.shelfModel, color: "var(--model)", dashed: true, points: backtest.months.map((m) => ({ x: monthLabel(m.date, true, lang), y: m.model })) },
                    ]}
                  />
                  <Legend series={[
                    { name: t.worldPrice(lower), color },
                    { name: t.shelfActual, color: "var(--shelf)" },
                    { name: t.shelfModel, color: "var(--model)", dashed: true },
                  ]} />
                  <p className="small muted">
                    {t.backtestText(pct(backtest.model_change_pct ?? 0, lang), pct(backtest.actual_change_pct ?? 0, lang),
                      backtestVerdict(backtest.model_change_pct ?? 0, backtest.actual_change_pct ?? 0))}
                  </p>
                </>
              ) : (
                <p className="empty">{t.noBacktest}</p>
              )}
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h3>{t.mostExposed(lower)}</h3>
              <span className="small muted">{t.atLeast(count(result.exposed_products, lang), result.products.length)}</span>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t.product}</th>
                    <th style={{ width: "34%" }}>{t.content(name)}</th>
                    {/* no price model for this commodity: the shelf column would be all "n/a" (QA-9) */}
                    {result.category.impact_pct !== null && <th className="r">{t.shelfPrice}</th>}
                  </tr>
                </thead>
                <tbody>
                  {result.products.map((p) => (
                    <tr key={p.code}>
                      <td>
                        <Link prefetch={false} href={path(lang, `/products/${p.code}`)}>{p.name ?? p.code}</Link>
                        <span className="sub">{[p.brands, p.category].filter(Boolean).join(", ")}</span>
                      </td>
                      <td>
                        <div className="bar-row" style={{ gridTemplateColumns: "1fr 52px" }}>
                          <span className="bar-track">
                            <span className="bar-fill" style={{ width: `${(p.exposure_pct / maxExposure) * 100}%`, background: color }} />
                          </span>
                          <span className="bar-value">{p.exposure_pct.toFixed(0)}%</span>
                        </div>
                      </td>
                      {result.category.impact_pct !== null && (
                        <td className={`r delta ${direction(p.estimated_price_change_pct)}`}>
                          {p.estimated_price_change_pct !== null ? pct(p.estimated_price_change_pct, lang) : <span className="fine">n/a</span>}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="fine">{result.note}</p>
          </section>
        </>
      )}
    </main>
  );
}
