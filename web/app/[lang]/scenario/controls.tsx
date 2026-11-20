"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";
import { dictionary, path, type Locale } from "@/lib/i18n";

// The scenario headline is the control: "What if [cocoa] rises [40]%?". Changing either updates the URL
// (/scenario?commodity=cocoa&shock=40) and the server re-renders the results below. The page passes a `key` built
// from both values, so the slider resets to the URL's value after every navigation.
export default function ScenarioControls({
  commodities, commodity, shock, lang,
}: {
  commodities: { id: string; name: string }[];
  commodity: string;
  shock: number;
  lang: Locale;
}) {
  // Read the dictionary here: its message functions can't be passed from a Server Component as props.
  const t = dictionary(lang).scenario;
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [value, setValue] = useState(shock);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  function go(nextCommodity: string, nextShock: number) {
    startTransition(() => router.replace(path(lang, `/scenario?commodity=${nextCommodity}&shock=${nextShock}`), { scroll: false }));
  }

  function onSlide(next: number) {
    setValue(next);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => go(commodity, next), 250); // wait until the slider rests
  }

  const verb = value >= 0 ? t.rises : t.falls;
  return (
    <div className="scenario-controls" data-pending={pending || undefined}>
      <h1 className="scenario-question">
        {t.whatIf}{" "}
        <label className="inline-select">
          <span className="visually-hidden">{t.commodity}</span>
          <select value={commodity} onChange={(e) => go(e.target.value, value)}>
            {commodities.map((c) => (
              <option key={c.id} value={c.id}>{c.name.toLowerCase()}</option>
            ))}
          </select>
        </label>{" "}
        {verb} <span className="inline-number">{Math.abs(value)}%</span>?
      </h1>
      <div className="slider">
        <input
          type="range" min={-50} max={150} step={5} value={value}
          onChange={(e) => onSlide(Number(e.target.value))}
          aria-label={t.sliderLabel}
        />
        <div className="slider-scale small muted" aria-hidden="true">
          <span>−50%</span><span>0</span><span>+50%</span><span>+100%</span><span>+150%</span>
        </div>
      </div>
      <p className="small muted" aria-live="polite">
        {pending ? t.recalculating : t.sliderHint}
      </p>
    </div>
  );
}
