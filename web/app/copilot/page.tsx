import Link from "next/link";
import { cleanName, getProduct, reformulate, type CopilotGoal, type RecipeItem } from "@/lib/api";
import SearchForm from "../search-form";

// Reformulation Copilot (C9): for one product, up to three recipes that keep every ingredient's function, improve the
// Nutri-Score and/or cut a commodity, shown as recipe bars (the whole product at 100%) before and after.

const GOALS: { id: CopilotGoal; label: string }[] = [
  { id: "both", label: "Healthier and less exposed" },
  { id: "nutriscore", label: "Healthier" },
  { id: "exposure", label: "Less exposed" },
];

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

export default async function CopilotPage(props: PageProps<"/copilot">) {
  const params = await props.searchParams;
  const code = typeof params.code === "string" ? params.code : "";
  const goal = (GOALS.find((g) => g.id === params.goal)?.id ?? "both") as CopilotGoal;

  if (!code) {
    return (
      <main className="page">
        <section className="head">
          <h1>Reformulate a product.</h1>
          <p className="lead">
            Pick a product. The Copilot proposes up to three recipes that keep what every ingredient does (sweetening,
            binding, fat…), improve the Nutri-Score, and use less of the commodity behind a price shock.
          </p>
          <SearchForm />
          <div className="row">
            <Link className="pill" href="/copilot?code=3017620420047">Try it on Nutella</Link>
          </div>
        </section>
      </main>
    );
  }

  const [product, result] = await Promise.all([getProduct(code), reformulate(code, goal)]);
  const name = product?.name ?? code;
  const ids = "error" in result ? [] : [result.original.recipe, ...result.reformulations.map((r) => r.recipe)].flat().map((r) => r.id);
  const colours = new Map([...new Set(ids)].map((id, i) => [id, PALETTE[i % PALETTE.length]]));
  const commodity = "error" in result ? null : result.commodity?.replace("_", " ");

  return (
    <main className="page">
      <section className="head">
        <Link href={`/products/${code}`} className="small muted">{name}</Link>
        <h1>
          {goal === "nutriscore" ? `A healthier ${name}.` : goal === "exposure" ? `${name} with less ${commodity ?? "commodity"}.`
            : `A healthier ${name}${commodity ? `, with less ${commodity}` : ""}.`}
        </h1>
        <nav className="row" aria-label="Goal">
          {GOALS.map((g) => (
            <Link key={g.id} href={`/copilot?code=${code}&goal=${g.id}`} className={g.id === goal ? "btn" : "btn btn-quiet"}
                  aria-current={g.id === goal ? "page" : undefined}>
              {g.label}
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
              <h3>Today&rsquo;s recipe</h3>
              <span className="small muted">
                {result.commodity && result.original.exposure_pct !== null && `${result.original.exposure_pct.toFixed(0)}% ${commodity}, `}
                Nutri-Score printed on the pack: {result.product.printed_nutriscore?.toUpperCase() ?? "unknown"}
              </span>
            </div>
            <RecipeBar recipe={result.original.recipe} colours={colours} label="Today's recipe" />
          </section>

          {result.caveats[0] && <p className="note">{result.caveats[0]}</p>}

          {result.reformulations.length === 0 ? (
            <p className="note">No recipe passed every check for this goal. Try another goal or another product.</p>
          ) : (
            result.reformulations.map((r, i) => (
              <section className="panel" key={i}>
                <div className="panel-head">
                  <h3>Proposal {i + 1}</h3>
                  <div className="row" style={{ gap: 8 }}>
                    {r.points_gained > 0 && <span className="pill pill-down">{r.points_gained} Nutri-Score points better</span>}
                    {r.exposure_cut_pp !== null && r.exposure_cut_pp > 0 && (
                      <span className="pill pill-down">{r.exposure_cut_pp.toFixed(0)} points less {commodity}</span>
                    )}
                  </div>
                </div>
                <RecipeBar recipe={r.recipe} colours={colours} label={`Proposal ${i + 1}`} />
                <div className="cols" style={{ gap: 20 }}>
                  <table className="table">
                    <thead><tr><th>Ingredient</th><th className="r">Today</th><th className="r">Proposed</th></tr></thead>
                    <tbody>
                      {r.changes.map((c) => (
                        <tr key={c.id}>
                          <td className="row" style={{ gap: 8 }}>
                            <span className="swatch" style={{ background: colours.get(c.id) }} />
                            {cleanName(c.name)}
                          </td>
                          <td className="r">{c.from_pct ? `${c.from_pct}%` : "none"}</td>
                          <td className={`r delta ${c.to_pct < c.from_pct ? "down" : ""}`}>{c.to_pct ? `${c.to_pct}%` : "removed"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <div className="stack">
                    <p>{r.why.replaceAll("_", "")}</p>
                    <div className="row" style={{ gap: 6 }}>
                      {Object.entries(r.constraints).map(([check, ok]) => (
                        <span key={check} className={ok ? "pill pill-down" : "pill pill-up"}>
                          {ok ? "✓" : "✗"} {check.replaceAll("_", " ")}
                        </span>
                      ))}
                      {!result.checks?.flavour_checked && <span className="pill">flavour not checked yet</span>}
                    </div>
                  </div>
                </div>
              </section>
            ))
          )}

          <section className="stack">
            <h3>Also read before using a proposal</h3>
            {result.caveats.slice(1).map((c) => <p key={c} className="note">{c}</p>)}
          </section>
        </>
      )}
    </main>
  );
}
