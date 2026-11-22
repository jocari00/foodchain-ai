import Link from "next/link";
import { connection } from "next/server";
import { euro, getRadar, perUnit } from "@/lib/api";
import { commodityName, dictionary, path, type Locale } from "@/lib/i18n";

// The trading-board strip under the navigation: each commodity's world price and its change over the last month.
export default async function Ticker({ lang }: { lang: Locale }) {
  await connection(); // fresh on every request, not frozen at build time
  let radar;
  try {
    radar = await getRadar(lang);
  } catch {
    return <div className="ticker-inner"><span className="tick">{dictionary(lang).ticker.unavailable}</span></div>;
  }
  return (
    <div className="ticker-inner">
      {/* the arrows are the change over the last month; the tables use 12 months (QA-11) */}
      <span className="tick tick-label">{dictionary(lang).ticker.period}</span>
      {radar.commodities.map((c) => {
        const change = c.price.change_1m_pct;
        return (
          <Link prefetch={false} key={c.id} className="tick" href={path(lang, `/scenario?commodity=${c.id}`)}>
            <b>{commodityName(lang, c.id, c.name)}</b>
            <span>{euro(c.price.value, lang)}{perUnit(c.price.unit)}</span>
            {change !== null && (
              <span className={change > 0 ? "up" : change < 0 ? "down" : undefined}>
                {change > 0 ? "▲" : change < 0 ? "▼" : ""} {Math.abs(change).toLocaleString(lang, { maximumFractionDigits: 1, minimumFractionDigits: 1 })}%
              </span>
            )}
          </Link>
        );
      })}
    </div>
  );
}
