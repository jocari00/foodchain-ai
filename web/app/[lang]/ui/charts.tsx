// Small SVG charts, no chart library: they render on the server (no client JavaScript) and use the colour
// tokens from globals.css, so they follow light/dark mode.

export type Point = { x: string; y: number | null };
export type Series = { name: string; color: string; points: Point[]; dashed?: boolean };

const W = 720; // viewBox width; the SVG scales to its container

function extent(values: number[], baseline?: number): [number, number] {
  const all = baseline !== undefined ? [...values, baseline] : values;
  let lo = Math.min(...all);
  let hi = Math.max(...all);
  if (lo === hi) { lo -= 1; hi += 1; }
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
}

function ticks(lo: number, hi: number, count = 4): number[] {
  const step = (hi - lo) / count;
  const magnitude = 10 ** Math.floor(Math.log10(step));
  const nice = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= step) ?? step;
  const start = Math.ceil(lo / nice) * nice;
  const out: number[] = [];
  for (let v = start; v <= hi + 1e-9; v += nice) out.push(Number(v.toFixed(6)));
  return out;
}

function fmt(v: number): string {
  return Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(1)}k` : Number.isInteger(v) ? String(v) : v.toFixed(1);
}

/** Multi-series line chart with a y grid, x labels (yearly by default) and labels at the line ends. */
export function LineChart({
  series, height = 260, baseline, format = fmt, xLabelEvery,
}: {
  series: Series[]; height?: number; baseline?: number; format?: (v: number) => string; xLabelEvery?: number;
}) {
  const xs = series.reduce<string[]>((acc, s) => (s.points.length > acc.length ? s.points.map((p) => p.x) : acc), []);
  const values = series.flatMap((s) => s.points.map((p) => p.y).filter((y): y is number => y !== null));
  if (xs.length < 2 || values.length === 0) return <p className="empty">Not enough data for a chart yet.</p>;
  const [lo, hi] = extent(values, baseline);
  const left = 44, right = 64, top = 12, bottom = 26;
  const x = (i: number) => left + (i / (xs.length - 1)) * (W - left - right);
  const y = (v: number) => top + (1 - (v - lo) / (hi - lo)) * (height - top - bottom);
  const every = xLabelEvery ?? Math.max(1, Math.round(xs.length / 6));
  // End labels, pushed apart so they never overlap.
  const ends = series
    .map((s) => {
      const last = [...s.points].reverse().find((p) => p.y !== null);
      return last ? { s, value: last.y as number, at: s.points.lastIndexOf(last) } : null;
    })
    .filter((e): e is { s: Series; value: number; at: number } => e !== null)
    .sort((a, b) => y(a.value) - y(b.value));
  const placed = ends.reduce<(typeof ends[number] & { yy: number })[]>((acc, e) => {
    const prev = acc.at(-1);
    return [...acc, { ...e, yy: Math.max(y(e.value), prev ? prev.yy + 14 : -Infinity) }];
  }, []);

  return (
    <svg className="chart line-chart" viewBox={`0 0 ${W} ${height}`} role="img"
         aria-label={series.map((s) => s.name).join(", ")}>
      {ticks(lo, hi).map((t) => (
        <g key={t}>
          <line className="grid-line" x1={left} x2={W - right} y1={y(t)} y2={y(t)} />
          <text x={left - 8} y={y(t) + 4} textAnchor="end">{format(t)}</text>
        </g>
      ))}
      {baseline !== undefined && (
        <g>
          <line x1={left} x2={W - right} y1={y(baseline)} y2={y(baseline)} stroke="var(--ink-3)" strokeDasharray="3 4" />
          {!ticks(lo, hi).includes(baseline) && <text x={left - 8} y={y(baseline) + 4} textAnchor="end">{format(baseline)}</text>}
        </g>
      )}
      {xs.map((label, i) => (i % every === 0 || i === xs.length - 1) && (
        <text key={label + i} className={i === 0 || i === xs.length - 1 ? "x-tick x-edge" : "x-tick"} x={x(i)} y={height - 6} textAnchor="middle">{label}</text>
      ))}
      {series.map((s) => {
        const d = s.points
          .map((p, i) => (p.y === null ? null : `${x(i).toFixed(1)},${y(p.y).toFixed(1)}`))
          .reduce<string[]>((parts, pt, i, arr) => {
            if (pt === null) return parts;
            parts.push(`${i === 0 || arr[i - 1] === null ? "M" : "L"}${pt}`);
            return parts;
          }, [])
          .join(" ");
        return <path key={s.name} d={d} fill="none" stroke={s.color} strokeWidth={2.5} strokeLinejoin="round"
                     strokeLinecap="round" strokeDasharray={s.dashed ? "6 5" : undefined} />;
      })}
      {placed.map(({ s, value, at, yy }) => (
        <g key={s.name}>
          <circle cx={x(at)} cy={y(value)} r={3.5} fill={s.color} />
          <text className="end-label" x={x(at) + 8} y={yy + 4} style={{ fill: s.color }}>{format(value)}</text>
        </g>
      ))}
    </svg>
  );
}

export function Legend({ series }: { series: Pick<Series, "name" | "color" | "dashed">[] }) {
  return (
    <div className="legend">
      {series.map((s) => (
        <span key={s.name}>
          <i style={{ background: s.dashed ? `repeating-linear-gradient(90deg, ${s.color} 0 5px, transparent 5px 8px)` : s.color }} />
          {s.name}
        </span>
      ))}
    </div>
  );
}

/** A tiny trend line for cards: no axes, filled area under the line. */
export function Sparkline({ values, color = "var(--ink)", height = 48 }: {
  values: number[]; color?: string; height?: number;
}) {
  if (values.length < 2) return null;
  const width = 240;
  // At least ±5% of the mean on the y-axis: sugar moving 0.324–0.330 €/kg must look flat, not like a sawtooth (QA2-9).
  const [rawLo, rawHi] = extent(values);
  const mid = (rawLo + rawHi) / 2, half = Math.max((rawHi - rawLo) / 2, Math.abs(mid) * 0.05);
  const [lo, hi] = [mid - half, mid + half];
  const pts = values.map((v, i) => [(i / (values.length - 1)) * width, (1 - (v - lo) / (hi - lo)) * (height - 4) + 2]);
  const line = pts.map(([px, py], i) => `${i ? "L" : "M"}${px.toFixed(1)},${py.toFixed(1)}`).join(" ");
  const gradient = `spark-${color.replace(/[^a-z0-9]/gi, "")}`;
  return (
    <svg className="chart" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.25" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={`${line} L${width},${height} L0,${height} Z`} fill={`url(#${gradient})`} />
      <path d={line} fill="none" stroke={color} strokeWidth={2} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Half-circle gauge for a probability (0..1). */
export function Gauge({ value, label }: { value: number; label: string }) {
  const r = 70, cx = 90, cy = 86;
  const angle = Math.PI * (1 - Math.min(Math.max(value, 0), 1));
  const end = [cx + r * Math.cos(angle), cy - r * Math.sin(angle)];
  const color = value >= 0.5 ? "var(--up)" : value >= 0.3 ? "var(--wheat)" : "var(--down)";
  return (
    <svg className="chart gauge" viewBox="0 0 180 104" role="img" aria-label={`${label}: ${Math.round(value * 100)}%`}>
      <path d={`M${cx - r},${cy} A${r},${r} 0 0 1 ${cx + r},${cy}`} fill="none" stroke="var(--sunken)" strokeWidth={14}
            strokeLinecap="round" />
      <path d={`M${cx - r},${cy} A${r},${r} 0 0 1 ${end[0].toFixed(1)},${end[1].toFixed(1)}`} fill="none" stroke={color}
            strokeWidth={14} strokeLinecap="round" />
      <text x={cx} y={cy - 8} textAnchor="middle" style={{ fontSize: 28, fontWeight: 750, fill: "var(--ink)" }}>
        {Math.round(value * 100)}%
      </text>
      <text x={cx} y={cy + 14} textAnchor="middle">{label}</text>
    </svg>
  );
}
