import Link from "next/link";
import { connection } from "next/server";
import { euro, getRadar, monthLabel, perUnit, type MonthValue, type RadarCommodity } from "@/lib/api";
import { Legend, LineChart, Sparkline } from "./ui/charts";
import SearchForm from "./search-form";

// FoodChain Radar: the home page. Opens with the finding the whole product is about (a world price moving and the
// shelf following), then one shelf tag per commodity, then where the shelf has caught up and where it hasn't.

function signed(v: number | null, digits = 1): string {
  if (v === null) return "n/a";
  return `${v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
}

// 4.96 -> "five times", 2.4 -> "2.4 times"
function times(index: number): string {
  const x = index / 100;
  const words = ["", "", "twice", "three times", "four times", "five times", "six times"];
  return Math.abs(x - Math.round(x)) < 0.15 && words[Math.round(x)] ? words[Math.round(x)] : `${x.toFixed(1)} times`;
}

// World price and shelf index on the same base (first common month = 100), month by month.
function rebased(world: MonthValue[], shelf: MonthValue[]) {
  const shelfBy = new Map(shelf.map((m) => [m.date, m.value]));
  const common = world.filter((m) => shelfBy.has(m.date));
  if (common.length < 2) return null;
  const w0 = common[0].value, s0 = shelfBy.get(common[0].date)!;
  return {
    start: common[0].date,
    end: common[common.length - 1].date,
    world: common.map((m) => ({ x: monthLabel(m.date, true), y: Number(((m.value / w0) * 100).toFixed(1)) })),
    shelf: common.map((m) => ({ x: monthLabel(m.date, true), y: Number(((shelfBy.get(m.date)! / s0) * 100).toFixed(1)) })),
  };
}

function ShelfTag({ c }: { c: RadarCommodity }) {
  const change = c.price.change_12m_pct;
  return (
    <Link className="tag" href={`/scenario?commodity=${c.id}`} aria-label={`${c.name}: open price shock scenario`}>
      <span className="tag-name">{c.name}</span>
      <span className="tag-price">
        {euro(c.price.value)}
        <small>{perUnit(c.price.unit)}</small>
      </span>
      <Sparkline values={c.price.history.slice(-24).map((m) => m.value)} height={36} />
      <span className="tag-foot">
        <span><b>{signed(change)}</b> 12 months</span>
        <span>{c.exposed_products.toLocaleString("en")} products</span>
      </span>
    </Link>
  );
}

export default async function Radar() {
  await connection();
  const radar = await getRadar();
  const cocoa = radar.commodities.find((c) => c.id === "cocoa");
  const story = cocoa ? rebased(cocoa.price.history, cocoa.retail.history) : null;
  const worldEnd = story?.world.at(-1)?.y ?? null;
  const shelfEnd = story?.shelf.at(-1)?.y ?? null;
  const peak = story ? Math.max(...story.world.map((p) => p.y ?? 0)) : null;

  return (
    <main className="page">
      <section className="split">
        <div className="head">
          <h1>
            {story && peak !== null && shelfEnd !== null
              ? `World cocoa hit ${times(peak)} its ${story.start.slice(0, 4)} price. Chocolate on Spanish shelves rose ${Math.round(shelfEnd - 100)}%.`
              : "How world commodity prices reach the supermarket shelf."}
          </h1>
          <p className="lead">
            FoodChain AI links {radar.commodities.reduce((n, c) => n + c.exposed_products, 0).toLocaleString("en")} product
            entries on Spanish shelves to the cocoa, coffee, sugar, wheat and sunflower oil inside them, and estimates
            how much of a world price shock ends up in the price you pay.
          </p>
          <SearchForm />
          <p className="fine">Try nocilla, galletas, café molido or pan de molde.</p>
        </div>

        <div className="panel" aria-label="Cocoa: world price against the Spanish chocolate shelf price">
          <div className="panel-head">
            <h3>Cocoa, {story ? `${monthLabel(story.start)} = 100` : "index"}</h3>
            {story && (
              <span className="small muted">
                Now: world {signed(worldEnd! - 100, 0)}, shelf {signed(shelfEnd! - 100, 0)}
              </span>
            )}
          </div>
          {story ? (
            <>
              <LineChart
                baseline={100}
                format={(v) => v.toFixed(0)}
                series={[
                  { name: "World cocoa price (EUR)", color: "var(--cocoa)", points: story.world },
                  { name: "Chocolate on Spanish shelves", color: "var(--shelf)", points: story.shelf },
                ]}
              />
              <Legend series={[
                { name: "World cocoa price (EUR)", color: "var(--cocoa)" },
                { name: "Chocolate on Spanish shelves (Eurostat)", color: "var(--shelf)" },
              ]} />
            </>
          ) : (
            <p className="empty">Price data is not loaded yet.</p>
          )}
        </div>
      </section>

      <section className="stack" aria-labelledby="tags-title">
        <div className="spread">
          <h2 id="tags-title">World prices{radar.as_of ? `, ${monthLabel(radar.as_of)}` : ""}</h2>
          <span className="small muted">Open a tag to simulate a price shock.</span>
        </div>
        <div className="tags">
          {radar.commodities.map((c) => <ShelfTag key={c.id} c={c} />)}
        </div>
      </section>

      <section className="cols">
        <div className="panel">
          <div className="panel-head">
            <h3>Has the shelf followed?</h3>
            <span className="fine">Last 12 months</span>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Commodity</th><th className="r">World price</th><th className="r">Shelf price</th><th>Price model</th></tr>
              </thead>
              <tbody>
                {radar.commodities.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <Link href={`/scenario?commodity=${c.id}`} className="row" style={{ gap: 8 }}>
                        <span className="swatch" style={{ background: `var(--${c.id})` }} />
                        {c.name}
                      </Link>
                      <span className="sub">{c.retail.label}</span>
                    </td>
                    <td className={`r delta ${(c.price.change_12m_pct ?? 0) > 0 ? "up" : "down"}`}>{signed(c.price.change_12m_pct)}</td>
                    <td className={`r delta ${(c.retail.change_12m_pct ?? 0) > 0 ? "up" : "down"}`}>{signed(c.retail.change_12m_pct)}</td>
                    <td>
                      {c.price_model_reliable
                        ? <span className="pill pill-down">Tested, used</span>
                        : <span className="pill">Exposure only</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="fine">
            &ldquo;Tested, used&rdquo;: the pass-through model beat every simple baseline on 2024–2026 data, so scenarios
            show a price estimate. Otherwise they show which products are exposed, without a price.
          </p>
        </div>

        <div className="stack">
          {cocoa?.supply_risk && (
            <Link className="panel" href="/risk">
              <div className="panel-head">
                <h3>Next cocoa harvest</h3>
                <span className="fine">Climate model</span>
              </div>
              <div className="bars">
                {cocoa.supply_risk.map((r) => (
                  <div className="bar-row" key={r.iso3}>
                    <span className="bar-label">{r.name}</span>
                    <span className="bar-track">
                      <span className="bar-fill" style={{
                        width: `${r.bad_harvest_probability * 100}%`,
                        background: r.bad_harvest_probability >= 0.5 ? "var(--up)" : "var(--ink)",
                      }} />
                    </span>
                    <span className="bar-value">{Math.round(r.bad_harvest_probability * 100)}%</span>
                  </div>
                ))}
              </div>
              <p className="small muted">Chance of a bad {cocoa.supply_risk[0].year} harvest, from rainfall, temperature and El Niño.</p>
            </Link>
          )}
          <Link className="panel" href="/chat">
            <div className="panel-head">
              <h3>Ask in plain language</h3>
            </div>
            <p className="muted">
              &ldquo;¿Cuánto subiría la Nutella si el cacao sube un 40%?&rdquo; The assistant answers with our models and
              shows every number&rsquo;s source.
            </p>
          </Link>
        </div>
      </section>
    </main>
  );
}
