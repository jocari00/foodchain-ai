import Link from "next/link";
import { getBacktest, getCommodities, monthLabel, runScenario, signedPct, tagLabel } from "@/lib/api";
import { Legend, LineChart } from "../ui/charts";
import ScenarioControls from "./controls";

// "What if cocoa rises 40%?": the category's shelf-price path over 12 months (C5), how the model did on the
// 2024–2026 months it never saw (backtest), and the products that contain the most of the commodity.
export default async function ScenarioPage(props: PageProps<"/scenario">) {
  const params = await props.searchParams;
  const commodity = typeof params.commodity === "string" ? params.commodity : "cocoa";
  const shockParam = typeof params.shock === "string" ? Number(params.shock) : 40;
  const shock = Number.isFinite(shockParam) ? Math.min(Math.max(Math.round(shockParam), -90), 500) : 40;
  const [commodities, result, backtest] = await Promise.all([
    getCommodities(), runScenario(commodity, shock), getBacktest(commodity),
  ]);
  const name = result?.name ?? commodity;
  const color = `var(--${commodity})`;
  const path = result?.category.impact_path_pct;
  const maxExposure = Math.max(1, ...(result?.products.map((p) => p.exposure_pct) ?? [1]));

  return (
    <main className="page">
      <ScenarioControls key={`${commodity}-${shock}`} commodities={commodities} commodity={commodity} shock={shock} />

      {!result ? (
        <p className="empty">There is no commodity called &ldquo;{commodity}&rdquo;. Pick one from the list above.</p>
      ) : (
        <>
          <section className="split">
            <div className="panel">
              <div className="panel-head">
                <h3>{result.category.label} in Spain</h3>
                <span className="fine">Eurostat {result.category.retail_index}</span>
              </div>
              {result.category.impact_pct !== null && path ? (
                <>
                  <div className="stack" style={{ gap: 4 }}>
                    <span className={`big-impact ${result.category.impact_pct >= 0 ? "up" : "down"}`}>
                      {signedPct(result.category.impact_pct)}
                    </span>
                    <span className="muted">
                      on the shelf after {result.horizon_months} months, if the world price
                      {shock >= 0 ? " rises" : " falls"} {Math.abs(shock)}% and stays there.
                    </span>
                  </div>
                  <LineChart
                    height={200}
                    baseline={0}
                    format={(v) => `${v > 0 ? "+" : ""}${v.toFixed(1)}%`}
                    xLabelEvery={3}
                    series={[{
                      name: "Cumulative shelf-price change",
                      color,
                      points: path.map((v, i) => ({ x: i === 0 ? "now" : `+${i}m`, y: v })),
                    }]}
                  />
                  <p className="fine">
                    Typical {name.toLowerCase()} content in this category: {result.category.typical_exposure_pct?.toFixed(1)}%.
                    Each product below is scaled by its own content.
                  </p>
                </>
              ) : (
                <div className="note">
                  Our price model for {name.toLowerCase()} did not beat simple baselines on 2024–2026 data, so we show which
                  products contain it, but no price estimate. That is a finding, not a gap: {name.toLowerCase()} is a small
                  share of what these products cost.
                </div>
              )}
            </div>

            <div className="panel">
              <div className="panel-head">
                <h3>Would the model have seen 2024 coming?</h3>
                {backtest?.through && <span className="fine">Dec 2023 = 100, to {monthLabel(backtest.through)}</span>}
              </div>
              {backtest && backtest.months.length > 1 ? (
                <>
                  <LineChart
                    height={230}
                    baseline={100}
                    format={(v) => v.toFixed(0)}
                    series={[
                      { name: "World price", color, points: backtest.months.map((m) => ({ x: monthLabel(m.date, true), y: m.world })) },
                      { name: "Shelf, actual", color: "var(--shelf)", points: backtest.months.map((m) => ({ x: monthLabel(m.date, true), y: m.actual })) },
                      { name: "Shelf, our model", color: "var(--model)", dashed: true, points: backtest.months.map((m) => ({ x: monthLabel(m.date, true), y: m.model })) },
                    ]}
                  />
                  <Legend series={[
                    { name: `World ${name.toLowerCase()} price`, color },
                    { name: "Shelf price, actual", color: "var(--shelf)" },
                    { name: "Shelf price, our model", color: "var(--model)", dashed: true },
                  ]} />
                  <p className="small muted">
                    Trained only on 2015–2023, then run month by month with the real world prices. It predicted
                    {" "}{signedPct(backtest.model_change_pct ?? 0)} against an actual {signedPct(backtest.actual_change_pct ?? 0)}:
                    {(backtest.model_change_pct ?? 0) < (backtest.actual_change_pct ?? 0)
                      ? " it gets the direction right and underestimates a shock bigger than anything in its training years."
                      : " close to what happened."}
                  </p>
                </>
              ) : (
                <p className="empty">No backtest for this commodity yet.</p>
              )}
            </div>
          </section>

          <section className="panel">
            <div className="panel-head">
              <h3>Products with the most {name.toLowerCase()}</h3>
              <span className="small muted">{result.exposed_products.toLocaleString("en")} products contain at least 1%</span>
            </div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Product</th>
                    <th style={{ width: "34%" }}>{name} content</th>
                    <th className="r">Shelf price</th>
                  </tr>
                </thead>
                <tbody>
                  {result.products.map((p) => (
                    <tr key={p.code}>
                      <td>
                        <Link href={`/products/${p.code}`}>{p.name ?? p.code}</Link>
                        <span className="sub">{[p.brands, tagLabel(p.category)].filter(Boolean).join(", ")}</span>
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
                        {p.estimated_price_change_pct !== null ? signedPct(p.estimated_price_change_pct) : <span className="fine">n/a</span>}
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
