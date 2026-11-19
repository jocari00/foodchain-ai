import Link from "next/link";
import { connection } from "next/server";
import { getRisk } from "@/lib/api";
import { Gauge } from "../ui/charts";

// Harvest risk (C4): the chance that the next cocoa harvest in each producing country comes in well below trend,
// from rainfall, temperature and El Niño, with the model's honest track record against simple rules.

const DRIVERS: Record<string, string> = {
  rain_prev: "Rain in the previous season",
  rain_same: "Rain in the growing season",
  temp_prev: "Heat in the previous season",
  temp_same: "Heat in the growing season",
  oni_late_prev: "El Niño late last year",
  oni_early: "El Niño early this year",
  prev_anomaly: "Last harvest's shortfall",
};

const BASELINES: Record<string, string> = {
  climatology: "Base rate (how often harvests fail)",
  el_nino_rule: "El Niño rule of thumb",
  persistence: "Same as last year",
};

export default async function RiskPage() {
  await connection();
  const risk = await getRisk();
  const countries = [...risk.countries].sort((a, b) => b.bad_harvest_probability - a.bad_harvest_probability);
  const top = countries[0];
  const drivers = Object.entries(risk.model?.drivers ?? {}).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  const maxDriver = Math.max(0.01, ...drivers.map(([, v]) => Math.abs(v)));

  if (!top) {
    return (
      <main className="page">
        <h1>Harvest risk</h1>
        <p className="empty">The harvest-risk model has not been published yet.</p>
      </main>
    );
  }

  return (
    <main className="page">
      <section className="head">
        <h1>
          {top.name}&rsquo;s {top.year} cocoa harvest has a {Math.round(top.bad_harvest_probability * 100)}% chance of
          coming in bad.
        </h1>
        <p className="lead">
          Côte d&rsquo;Ivoire and Ghana grow over half the world&rsquo;s cocoa. When their harvest fails, world prices jump
          and, months later, so does chocolate in Spain. This model reads the weather in both countries to warn before
          the harvest is in.
        </p>
      </section>

      <section className="cols">
        {countries.map((c) => (
          <div className="panel" key={c.iso3}>
            <div className="panel-head">
              <h3>{c.name}</h3>
              {c.world_share_pct && <span className="fine">About {c.world_share_pct}% of world cocoa</span>}
            </div>
            <Gauge value={c.bad_harvest_probability} label={`chance of a bad ${c.year} harvest`} />
            <p className="small muted">
              &ldquo;Bad&rdquo; means production at least one standard deviation below its long-run trend (FAOSTAT).
            </p>
          </div>
        ))}
      </section>

      <section className="cols">
        <div className="panel">
          <div className="panel-head">
            <h3>What drives the forecast</h3>
            <span className="fine">Standardised effect on the odds</span>
          </div>
          <div className="bars">
            {drivers.map(([key, value]) => (
              <div className="bar-row" key={key}>
                <span className="bar-label">{DRIVERS[key] ?? key}</span>
                <span className="bar-track">
                  <span className="bar-fill" style={{
                    width: `${(Math.abs(value) / maxDriver) * 100}%`,
                    background: value > 0 ? "var(--up)" : "var(--down)",
                  }} />
                </span>
                <span className={`bar-value ${value > 0 ? "up" : "down"}`}>{value > 0 ? "+" : ""}{value.toFixed(2)}</span>
              </div>
            ))}
          </div>
          <p className="fine">Red raises the chance of a bad harvest, green lowers it. Logistic regression on standardised features.</p>
        </div>

        <div className="panel">
          <div className="panel-head">
            <h3>How good is it?</h3>
            <span className="fine">AUC on past harvests it never saw</span>
          </div>
          <div className="table-wrap">
            <table className="table">
              <tbody>
                <tr>
                  <td><b>This model</b></td>
                  <td className="r delta">{risk.model?.auc?.toFixed(2) ?? "n/a"}</td>
                </tr>
                {Object.entries(risk.model?.baselines_auc ?? {}).map(([name, auc]) => (
                  <tr key={name}>
                    <td>{BASELINES[name] ?? name}</td>
                    <td className="r">{auc.toFixed(2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">
            AUC 0.5 is a coin toss and 1.0 is perfect. The model beats the base rate and the El Niño rule, but not yet
            &ldquo;same as last year&rdquo;: a bad harvest tends to follow a bad harvest. We report that rather than hide it.
          </p>
          <Link className="link small" href="/scenario?commodity=cocoa&shock=40">What a cocoa price shock does to Spanish shelves</Link>
        </div>
      </section>
    </main>
  );
}
