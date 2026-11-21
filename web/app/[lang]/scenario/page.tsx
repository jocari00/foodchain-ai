import Link from "next/link";
import { getBacktest, getCommodities, monthLabel, pct, runScenario } from "@/lib/api";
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

// "What if cocoa rises 40%?": the category's shelf-price path over 12 months (C5), how the model did on the
// 2024–2026 months it never saw (backtest), and the products that contain the most of the commodity.
export default async function ScenarioPage(props: PageProps<"/[lang]/scenario">) {
  const lang = asLocale((await props.params).lang);
  const t = dictionary(lang).scenario;
  const params = await props.searchParams;
  const commodity = typeof params.commodity === "string" ? params.commodity : "cocoa";
  const shockParam = typeof params.shock === "string" ? Number(params.shock) : 40;
  const shock = Number.isFinite(shockParam) ? Math.min(Math.max(Math.round(shockParam), -90), 500) : 40;
  const [commodities, result, backtest] = await Promise.all([
    getCommodities(), runScenario(commodity, shock, lang), getBacktest(commodity),
  ]);
  const name = result ? commodityName(lang, commodity, result.name) : commodity;
  const lower = name.toLowerCase();
  const color = `var(--${commodity})`;
  const impactPath = result?.category.impact_path_pct;
  const maxExposure = Math.max(1, ...(result?.products.map((p) => p.exposure_pct) ?? [1]));

  return (
    <main className="page">
      <ScenarioControls key={`${commodity}-${shock}`} commodities={commodities.map((c) => ({ id: c.id, name: commodityName(lang, c.id, c.name) }))}
        commodity={commodity} shock={shock} lang={lang} />

      {!result ? (
        <p className="empty">{t.unknown(commodity)}</p>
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
                    <span className={`big-impact ${result.category.impact_pct >= 0 ? "up" : "down"}`}>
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
                {backtest?.through && <span className="fine">{t.backtestRange(monthLabel(backtest.through, false, lang))}</span>}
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
              <span className="small muted">{t.atLeast(result.exposed_products.toLocaleString(lang))}</span>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>{t.product}</th>
                    <th style={{ width: "34%" }}>{t.content(name)}</th>
                    <th className="r">{t.shelfPrice}</th>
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
                      <td className={`r delta ${(p.estimated_price_change_pct ?? 0) >= 0 ? "up" : "down"}`}>
                        {p.estimated_price_change_pct !== null ? pct(p.estimated_price_change_pct, lang) : <span className="fine">n/a</span>}
                      </td>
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
