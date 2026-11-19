import Link from "next/link";
import { connection } from "next/server";
import { euro, getRadar, perUnit } from "@/lib/api";

// The trading-board strip under the navigation: each commodity's world price and its change over the last month.
export default async function Ticker() {
  await connection(); // fresh on every request, not frozen at build time
  let radar;
  try {
    radar = await getRadar();
  } catch {
    return <div className="ticker-inner"><span className="tick">World prices are unavailable right now</span></div>;
  }
  return (
    <div className="ticker-inner">
      {radar.commodities.map((c) => {
        const change = c.price.change_1m_pct;
        return (
          <Link key={c.id} className="tick" href={`/scenario?commodity=${c.id}`}>
            <b>{c.name}</b>
            <span>{euro(c.price.value)}{perUnit(c.price.unit)}</span>
            {change !== null && (
              <span className={change > 0 ? "up" : change < 0 ? "down" : undefined}>
                {change > 0 ? "▲" : change < 0 ? "▼" : ""} {Math.abs(change).toFixed(1)}%
              </span>
            )}
          </Link>
        );
      })}
    </div>
  );
}
