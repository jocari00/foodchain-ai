import Link from "next/link";
import { connection } from "next/server";
import { getRisk } from "@/lib/api";
import { asLocale, dictionary, path } from "@/lib/i18n";
import { Gauge } from "../ui/charts";

// Harvest risk (C4): the chance that the next cocoa harvest in each producing country comes in well below trend,
// from rainfall, temperature and El Niño, with the model's honest track record against simple rules.

export default async function RiskPage(props: PageProps<"/[lang]/risk">) {
  const lang = asLocale((await props.params).lang);
  const t = dictionary(lang).risk;
  await connection();
  const risk = await getRisk(lang);
  const countries = [...risk.countries].sort((a, b) => b.bad_harvest_probability - a.bad_harvest_probability);
  const top = countries[0];
  const drivers = Object.entries(risk.model?.drivers ?? {}).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  const maxDriver = Math.max(0.01, ...drivers.map(([, v]) => Math.abs(v)));

  if (!top) {
    return (
      <main className="page">
        <h1>{t.title}</h1>
        <p className="empty">{t.notPublished}</p>
      </main>
    );
  }

  return (
    <main className="page">
      <section className="head">
        <h1>{t.headline(top.name, top.year, Math.round(top.bad_harvest_probability * 100))}</h1>
        <p className="lead">{t.lead}</p>
      </section>

      <section className="cols">
        {countries.map((c) => (
          <div className="panel" key={c.iso3}>
            <div className="panel-head">
              <h3>{c.name.replaceAll("'", "’")}</h3>
              {c.world_share_pct && <span className="fine">{t.share(c.world_share_pct)}</span>}
            </div>
            <Gauge value={c.bad_harvest_probability} label={t.gauge(c.year)} />
            <p className="small muted">{t.bad}</p>
          </div>
        ))}
      </section>

      <section className="cols">
        <div className="panel">
          <div className="panel-head">
            <h3>{t.drivers}</h3>
            <span className="fine">{t.driversUnit}</span>
          </div>
          <div className="bars">
            {drivers.map(([key, value]) => (
              <div className="bar-row" key={key}>
                <span className="bar-label">{t.driverNames[key] ?? key}</span>
                <span className="bar-track">
                  <span className="bar-fill" style={{
                    width: `${(Math.abs(value) / maxDriver) * 100}%`,
                    background: value > 0 ? "var(--up)" : "var(--down)",
                  }} />
                </span>
                <span className={`bar-value ${value > 0 ? "up" : "down"}`}>{value > 0 ? "+" : value < 0 ? "−" : ""}{Math.abs(value).toLocaleString(lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
              </div>
            ))}
          </div>
          <p className="fine">{t.driversNote}</p>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h3>{t.howGood}</h3>
            <span className="fine">{t.aucUnseen}</span>
          </div>
          <div className="table-wrap">
            <table className="table">
              <tbody>
                <tr>
                  <td><b>{t.thisModel}</b></td>
                  <td className="r delta">{risk.model?.auc?.toLocaleString(lang, { minimumFractionDigits: 2 }) ?? "n/a"}</td>
                </tr>
                {Object.entries(risk.model?.baselines_auc ?? {}).map(([name, auc]) => (
                  <tr key={name}>
                    <td>{t.baselines[name] ?? name}</td>
                    <td className="r">{auc.toLocaleString(lang, { minimumFractionDigits: 2 })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">{t.aucNote}</p>
          <Link prefetch={false} className="link small" href={path(lang, "/scenario?commodity=cocoa&shock=40")}>{t.link}</Link>
        </div>
      </section>
    </main>
  );
}
