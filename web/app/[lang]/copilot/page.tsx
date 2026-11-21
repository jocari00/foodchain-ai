import Link from "next/link";
import { cleanName, getProduct, reformulate, type CopilotGoal, type RecipeItem } from "@/lib/api";
import { asLocale, commodityName, dictionary, path } from "@/lib/i18n";
import SearchForm from "../search-form";

// Reformulation Copilot (C9): for one product, up to three recipes that keep every ingredient's function, improve the
// Nutri-Score and/or cut a commodity, shown as recipe bars (the whole product at 100%) before and after.

const GOALS: CopilotGoal[] = ["both", "nutriscore", "exposure"];

// The same ingredient keeps the same colour in every bar of the page.
const PALETTE = ["#5b7fd6", "#c9952b", "#6f86a6", "#a0522d", "#1b8a7a", "#6b3e26", "#e0a800", "#8a6fb3", "#4a5a70", "#b44a3a"];

function RecipeBar({ recipe, colours, label }: { recipe: RecipeItem[]; colours: Map<string, string>; label: string }) {
  return (
    <div className="recipe" role="img" aria-label={`${label}: ${recipe.map((r) => `${cleanName(r.name)} ${r.share_pct}%`).join(", ")}`}>
      {recipe.map((r) => (
        <span key={r.id} className="recipe-seg" style={{ width: `${r.share_pct}%`, background: colours.get(r.id) }}
              title={`${cleanName(r.name)}: ${r.share_pct}%`}>
          {r.share_pct >= 9 && <span>{cleanName(r.name)} {r.share_pct.toFixed(0)}%</span>}
        </span>
      ))}
    </div>
  );
}

export default async function CopilotPage(props: PageProps<"/[lang]/copilot">) {
  const lang = asLocale((await props.params).lang);
  const dict = dictionary(lang);
  const t = dict.copilot;
  const params = await props.searchParams;
  const code = typeof params.code === "string" ? params.code : "";
  const goal = (GOALS.find((g) => g === params.goal) ?? "both") as CopilotGoal;

  if (!code) {
    return (
      <main className="page">
        <section className="head">
          <h1>{t.title}</h1>
          <p className="lead">{t.lead}</p>
          <SearchForm lang={lang} t={dict} />
          <div className="row">
            <Link prefetch={false} className="pill" href={path(lang, "/copilot?code=3017620420047")}>{t.tryNutella}</Link>
          </div>
        </section>
      </main>
    );
  }

  const [product, result] = await Promise.all([getProduct(code, lang), reformulate(code, goal, lang)]);
  const name = product?.name ?? code;
  const ids = "error" in result ? [] : [result.original.recipe, ...result.reformulations.map((r) => r.recipe)].flat().map((r) => r.id);
  const colours = new Map([...new Set(ids)].map((id, i) => [id, PALETTE[i % PALETTE.length]]));
  const commodity = "error" in result || !result.commodity ? null
    : commodityName(lang, result.commodity, result.commodity.replace("_", " ")).toLowerCase();

  return (
    <main className="page">
      <section className="head">
        <Link prefetch={false} href={path(lang, `/products/${code}`)} className="small muted">{name}</Link>
        <h1>
          {"error" in result ? t.headlineError(name) // no promise of a result when there is none (QA-55)
            : goal === "nutriscore" ? t.headlineHealthier(name) : goal === "exposure" ? t.headlineLess(name, commodity ?? t.commodityFallback)
            : t.headlineBoth(name, commodity)}
        </h1>
        <nav className="row" aria-label={t.goal}>
          {GOALS.map((g) => (
            <Link prefetch={false} key={g} href={path(lang, `/copilot?code=${code}&goal=${g}`)} className={g === goal ? "btn" : "btn btn-quiet"}
                  aria-current={g === goal ? "page" : undefined}>
              {t.goals[g]}
            </Link>
          ))}
        </nav>
      </section>

      {"error" in result ? (
        <p className="note">{result.error}</p>
      ) : (
        <>
          <section className="panel">
            <div className="panel-head">
              <h3>{t.today}</h3>
              <span className="small muted">
                {result.commodity && result.original.exposure_pct !== null && `${result.original.exposure_pct.toFixed(0)}% ${commodity}, `}
                {t.printed(result.product.printed_nutriscore?.toUpperCase() ?? t.unknown)}
              </span>
            </div>
            <RecipeBar recipe={result.original.recipe} colours={colours} label={t.today} />
          </section>

          {result.warnings?.map((w) => <p key={w.code} className="note note-warn">{w.text}</p>)}
          {result.caveats[0] && <p className="note">{result.caveats[0]}</p>}

          {result.reformulations.length === 0 ? (
            <p className="note">{t.noneValid}</p>
          ) : (
            result.reformulations.map((r, i) => (
              <section className="panel" key={i}>
                <div className="panel-head">
                  <h3>{t.proposal(i + 1)}</h3>
                  <div className="row" style={{ gap: 8 }}>
                    {r.points_gained > 0 && <span className="pill pill-down">{t.pointsBetter(r.points_gained)}</span>}
                    {r.exposure_cut_pp !== null && r.exposure_cut_pp > 0 && (
                      <span className="pill pill-down">{t.pointsLess(r.exposure_cut_pp.toFixed(0), commodity)}</span>
                    )}
                  </div>
                </div>
                <RecipeBar recipe={r.recipe} colours={colours} label={t.proposal(i + 1)} />
                <div className="cols" style={{ gap: 20 }}>
                  <table className="table">
                    <thead><tr><th>{t.ingredient}</th><th className="r">{t.todayCol}</th><th className="r">{t.proposed}</th></tr></thead>
                    <tbody>
                      {r.changes.map((c) => (
                        <tr key={c.id}>
                          <td className="row" style={{ gap: 8 }}>
                            <span className="swatch" style={{ background: colours.get(c.id) }} />
                            {cleanName(c.name)}
                          </td>
                          <td className="r">{c.from_pct ? `${c.from_pct.toLocaleString(lang)}%` : t.none}</td>
                          <td className={`r delta ${c.to_pct < c.from_pct ? "down" : ""}`}>{c.to_pct ? `${c.to_pct.toLocaleString(lang)}%` : t.removed}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="stack">
                    <p>{r.why.replaceAll("_", "")}</p>
                    <div className="row" style={{ gap: 6 }}>
                      {Object.entries(r.constraints).map(([check, ok]) => (
                        <span key={check} className={ok ? "pill pill-down" : "pill pill-up"}>
                          {ok ? "✓" : "✗"} {t.checks[check] ?? check.replaceAll("_", " ")}
                        </span>
                      ))}
                      {!result.checks?.flavour_checked && <span className="pill">{t.flavourNotChecked}</span>}
                    </div>
                  </div>
                </div>
              </section>
            ))
          )}

          <section className="stack">
            <h3>{t.alsoRead}</h3>
            {result.caveats.slice(1).map((c) => <p key={c} className="note">{c}</p>)}
          </section>
        </>
      )}
    </main>
  );
}
