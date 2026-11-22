import Link from "next/link";
import { connection } from "next/server";
import { count, euro, getRadar, monthLabel, pct, perUnit, type MonthValue, type RadarCommodity } from "@/lib/api";
import { asLocale, commodityName, dictionary, path, type Dictionary, type Locale } from "@/lib/i18n";
import { Legend, LineChart, Sparkline } from "./ui/charts";

// FoodChain Radar: the home page. Opens with the finding the whole product is about (a world price moving and the
// shelf following), then one shelf tag per commodity, then where the shelf has caught up and where it hasn't.

// 4.96 -> "five times" / "cinco veces"; 2.4 -> "2.4 times"
function times(index: number, t: Dictionary, lang: Locale): string {
  const x = index / 100;
  const word = t.radar.times[Math.round(x)];
  return Math.abs(x - Math.round(x)) < 0.15 && word ? word : t.radar.timesN(x.toLocaleString(lang, { maximumFractionDigits: 1 }));
}

// World price and shelf index on the same base (first common month = 100), month by month.
function rebased(world: MonthValue[], shelf: MonthValue[], lang: Locale) {
  const shelfBy = new Map(shelf.map((m) => [m.date, m.value]));
  const common = world.filter((m) => shelfBy.has(m.date));
  if (common.length < 2) return null;
  const w0 = common[0].value, s0 = shelfBy.get(common[0].date)!;
  return {
    start: common[0].date,
    end: common[common.length - 1].date,
    world: common.map((m) => ({ x: monthLabel(m.date, true, lang), y: Number(((m.value / w0) * 100).toFixed(1)) })),
    shelf: common.map((m) => ({ x: monthLabel(m.date, true, lang), y: Number(((shelfBy.get(m.date)! / s0) * 100).toFixed(1)) })),
  };
}

// "up" (red) for a rise, "down" (green) for a fall, nothing for no change or a missing value.
const direction = (v: number | null | undefined) => (v == null || v === 0 ? "" : v > 0 ? "up" : "down");

// One row per commodity: world price, change over 12 months, the last two years as a sparkline, and how many Spanish
// products contain it. The whole row opens that commodity's price-shock scenario.
function MarketRow({ c, t, lang }: { c: RadarCommodity; t: Dictionary; lang: Locale }) {
  const change = c.price.change_12m_pct;
  const name = commodityName(lang, c.id, c.name);
  return (
    <tr>
      <td>
        <Link prefetch={false} className="market-name" href={path(lang, `/scenario?commodity=${c.id}`)} aria-label={t.radar.tagAria(name)}>
          <span className="swatch" style={{ background: `var(--${c.id})` }} />
          {name}
        </Link>
      </td>
      <td className="r market-price">{euro(c.price.value, lang)}<small>{perUnit(c.price.unit)}</small></td>
      <td className={`r delta ${direction(change)}`}>{pct(change, lang)}</td>
      <td className="hide-sm spark-cell"><div className="spark"><Sparkline values={c.price.history.slice(-24).map((m) => m.value)} color={`var(--${c.id})`} height={28} /></div></td>
      <td className="r hide-sm">{count(c.exposed_products, lang)}</td>
    </tr>
  );
}

export default async function Radar(props: PageProps<"/[lang]">) {
  const lang = asLocale((await props.params).lang);
  const t = dictionary(lang);
  await connection();
  const radar = await getRadar(lang);
  const cocoa = radar.commodities.find((c) => c.id === "cocoa");
  const story = cocoa ? rebased(cocoa.price.history, cocoa.retail.history, lang) : null;
  const worldEnd = story?.world.at(-1)?.y ?? null;
  const shelfEnd = story?.shelf.at(-1)?.y ?? null;
  const peak = story ? Math.max(...story.world.map((p) => p.y ?? 0)) : null;

  const links = radar.commodities.reduce((n, c) => n + c.exposed_products, 0);
  const worstHarvest = cocoa?.supply_risk ? [...cocoa.supply_risk].sort((a, b) => b.bad_harvest_probability - a.bad_harvest_probability)[0] : null;
  const delta = (v: number | null | undefined) => <span className={`delta ${direction(v)}`}>{pct(v ?? null, lang)}</span>;

  return (
    <main className="page">
      <section className="head">
        <h1>
          {story && peak !== null && shelfEnd !== null
            ? t.radar.headline(times(peak, t, lang), story.start.slice(0, 4), Math.round(shelfEnd - 100))
            : t.radar.headlineFallback}
        </h1>
        <p className="lead">{t.radar.lead(count(links, lang))}</p>
      </section>

      <section className="kpis" aria-label={t.radar.pricesTitleBare}>
        {cocoa && (
          <Link prefetch={false} className="kpi" href={path(lang, "/scenario?commodity=cocoa")}>
            <span className="kpi-label">{t.radar.kpiCocoa}</span>
            <span className="kpi-value">{euro(cocoa.price.value, lang)}<small>{perUnit(cocoa.price.unit)}</small></span>
            <span className="kpi-foot">{delta(cocoa.price.change_12m_pct)}{t.radar.months12}</span>
          </Link>
        )}
        {cocoa && (
          <Link prefetch={false} className="kpi" href={path(lang, "/scenario?commodity=cocoa")}>
            <span className="kpi-label">{t.radar.kpiShelf}</span>
            <span className="kpi-value">{pct(cocoa.retail.change_12m_pct, lang)}</span>
            <span className="kpi-foot">{t.radar.months12}, Eurostat</span>
          </Link>
        )}
        <Link prefetch={false} className="kpi" href={path(lang, "/search")}>
          <span className="kpi-label">{t.radar.kpiLinks}</span>
          <span className="kpi-value">{count(links, lang)}</span>
          <span className="kpi-foot">{t.radar.kpiLinksFoot}</span>
        </Link>
        {worstHarvest && (
          <Link prefetch={false} className="kpi" href={path(lang, "/risk")}>
            <span className="kpi-label">{t.radar.kpiHarvest}</span>
            <span className={`kpi-value ${worstHarvest.bad_harvest_probability >= 0.5 ? "up" : ""}`}>{Math.round(worstHarvest.bad_harvest_probability * 100)}%</span>
            <span className="kpi-foot">{t.radar.kpiHarvestFoot(worstHarvest.name, worstHarvest.year)}</span>
          </Link>
        )}
      </section>

      <section className="dash">
        <div className="panel" aria-label={t.radar.worldCocoa}>
          <div className="panel-head">
            <h3>{story ? t.radar.chartTitle(monthLabel(story.start, false, lang)) : t.radar.chartIndex}</h3>
            {story && (
              <span className="small muted">
                {t.radar.now(pct(worldEnd! - 100, lang, 0), pct(shelfEnd! - 100, lang, 0))}
              </span>
            )}
          </div>
          {story ? (
            <>
              <LineChart
                baseline={100}
                format={(v) => v.toFixed(0)}
                series={[
                  { name: t.radar.worldCocoa, color: "var(--cocoa)", points: story.world },
                  { name: t.radar.shelfChocolate, color: "var(--shelf)", points: story.shelf },
                ]}
              />
              <Legend series={[
                { name: t.radar.worldCocoa, color: "var(--cocoa)" },
                { name: t.radar.shelfChocolateSource, color: "var(--shelf)" },
              ]} />
            </>
          ) : (
            <p className="empty">{t.radar.noData}</p>
          )}
        </div>
        <div className="stack">
          {cocoa?.supply_risk && (
            <Link prefetch={false} className="panel" href={path(lang, "/risk")}>
              <div className="panel-head">
                <h3>{t.radar.harvest}</h3>
                <span className="fine">{t.radar.climateModel}</span>
              </div>
              <div className="bars">
                {[...cocoa.supply_risk].sort((a, b) => b.bad_harvest_probability - a.bad_harvest_probability).map((r) => (  // same order as /risk (QA2-11)
                  <div className="bar-row" key={r.iso3}>
                    <span className="bar-label">{r.name.replaceAll("'", "’")}</span>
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
              <p className="small muted">{t.radar.harvestNote(cocoa.supply_risk[0].year)}</p>
            </Link>
          )}
          <Link prefetch={false} className="panel" href={path(lang, `/chat?q=${encodeURIComponent(t.radar.askQuestion)}`)}>
            <div className="panel-head">
              <h3>{t.radar.askTitle}</h3>
            </div>
            <p className="muted">{t.radar.askBody}</p>
          </Link>
        </div>
      </section>

      <section className="stack" aria-labelledby="tags-title">
        <div className="spread">
          <h2 id="tags-title">{radar.as_of ? t.radar.pricesTitle(monthLabel(radar.as_of, false, lang)) : t.radar.pricesTitleBare}</h2>
          <span className="small muted">{t.radar.openTag}</span>
        </div>
        <div className="panel">
          <div className="table-wrap">
            <table className="market">
              <thead>
                <tr>
                  <th>{t.radar.commodity}</th><th className="r">{t.radar.price}</th><th className="r">{t.radar.months12}</th>
                  <th className="hide-sm">{t.radar.months24}</th><th className="r hide-sm">{t.radar.products}</th>
                </tr>
              </thead>
              <tbody>
                {radar.commodities.map((c) => <MarketRow key={c.id} c={c} t={t} lang={lang} />)}
              </tbody>
            </table>
          </div>
          <p className="fine">{t.radar.unitsNote}</p>
        </div>
      </section>

      <section className="cols">
        <div className="panel">
          <div className="panel-head">
            <h3>{t.radar.followed}</h3>
            <span className="fine">{t.radar.last12}</span>
          </div>
          <div className="table-wrap">
            <table className="table followed">
              <thead>
                <tr><th>{t.radar.commodity}</th><th className="r">{t.radar.world}</th><th className="r">{t.radar.shelf}</th><th>{t.radar.model}</th></tr>
              </thead>
              <tbody>
                {radar.commodities.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <Link prefetch={false} href={path(lang, `/scenario?commodity=${c.id}`)} className="row" style={{ gap: 8 }}>
                        <span className="swatch" style={{ background: `var(--${c.id})` }} />
                        {commodityName(lang, c.id, c.name)}
                      </Link>
                      <span className="sub">{c.retail.label}</span>
                    </td>
                    <td className={`r delta ${direction(c.price.change_12m_pct)}`}>{pct(c.price.change_12m_pct, lang)}</td>
                    <td className={`r delta ${direction(c.retail.change_12m_pct)}`}>{pct(c.retail.change_12m_pct, lang)}</td>
                    <td>
                      {c.price_model_reliable
                        ? <span className="pill pill-down">{t.radar.tested}</span>
                        : <span className="pill">{t.radar.exposureOnly}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="fine">{t.radar.testedNote}</p>
        </div>

      </section>
    </main>
  );
}
