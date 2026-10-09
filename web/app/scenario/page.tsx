import Link from "next/link";
import { getCommodities, runScenario, signedPct, tagLabel } from "@/lib/api";
import styles from "../page.module.css";

// "What if cocoa rises 40%?" → most exposed products and their estimated shelf-price change.
// Plain GET form: /scenario?commodity=cocoa&shock=40 (no client JavaScript needed).
export default async function ScenarioPage(props: PageProps<"/scenario">) {
  const params = await props.searchParams;
  const commodities = await getCommodities();
  const commodity = typeof params.commodity === "string" ? params.commodity : "cocoa";
  const shockParam = typeof params.shock === "string" ? Number(params.shock) : 40;
  const shock = Number.isFinite(shockParam) ? Math.min(Math.max(shockParam, -90), 500) : 40;
  const result = await runScenario(commodity, shock);

  return (
    <main className={styles.main}>
      <Link href="/">← FoodChain AI</Link>
      <h1>Commodity shock scenario</h1>

      <form action="/scenario" className={styles.search}>
        <select name="commodity" defaultValue={commodity} aria-label="Commodity">
          {commodities.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <input name="shock" type="number" step="1" min={-90} max={500} defaultValue={shock} aria-label="Price change %" />
        <span className={styles.muted}>%</span>
        <button type="submit">Run</button>
      </form>

      {!result ? (
        <p>Unknown commodity.</p>
      ) : (
        <>
          <h2>
            {result.name} {signedPct(result.shock_pct)} → {result.category.label}
          </h2>
          {result.category.impact_pct !== null ? (
            <p>
              Estimated shelf-price change for the category after {result.horizon_months} months:{" "}
              <strong>{signedPct(result.category.impact_pct)}</strong>
              <span className={styles.muted}>
                {" "}
                (typical {result.name.toLowerCase()} content in the category:{" "}
                {result.category.typical_exposure_pct?.toFixed(1)}%)
              </span>
            </p>
          ) : (
            <p className={styles.muted}>No price estimate for this commodity yet.</p>
          )}
          <p className={styles.muted}>{result.note}</p>

          <p>
            {result.exposed_products.toLocaleString("en")} exposed products (≥1% of the product). Most exposed:
          </p>
          <table className={styles.table}>
            <thead>
              <tr>
                <th align="left">Product</th>
                <th align="right">{result.name} content</th>
                <th align="right">Est. price change</th>
              </tr>
            </thead>
            <tbody>
              {result.products.map((p) => (
                <tr key={p.code}>
                  <td>
                    <Link href={`/products/${p.code}`}>{p.name ?? p.code}</Link>
                    <span className={styles.muted}>
                      {" "}
                      {[p.brands, tagLabel(p.category)].filter(Boolean).join(" · ")}
                    </span>
                  </td>
                  <td align="right">{p.exposure_pct.toFixed(1)}%</td>
                  <td align="right">
                    {p.estimated_price_change_pct !== null ? signedPct(p.estimated_price_change_pct) : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </main>
  );
}
