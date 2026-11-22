import type { Metadata } from "next";
import Link from "next/link";
import {
  getProduct,
  getProductExposure,
  getMyWatches,
  getSubstitutes,
  pct,
  type Ingredient,
  type Substitutes,
} from "@/lib/api";
import { authConfig, currentUser } from "@/lib/auth";
import NotFoundView from "../../ui/not-found-view";
import { asLocale, commodityName, dictionary, path, type Dictionary, type Locale } from "@/lib/i18n";

// One product: what it is made of, how exposed it is to each commodity, what a world price shock would do to its
// shelf price, and less-exposed alternatives in the same category.

const SHOCK = 40;

// Nutrients in the order of a nutrition label; anything else after them (QA-43).
const NUTRIENT_ORDER = ["energy-kcal", "fat", "saturated-fat", "carbohydrates", "sugars", "fiber", "proteins", "salt"];
function nutrientsInOrder(values: Record<string, number>): [string, number][] {
  const rank = (k: string) => (NUTRIENT_ORDER.includes(k) ? NUTRIENT_ORDER.indexOf(k) : NUTRIENT_ORDER.length);
  return Object.entries(values).map(([k, v]) => [k, Number(v)] as [string, number]).sort((a, b) => rank(a[0]) - rank(b[0]));
}

function IngredientList({ items, label, lang, depth = 0, hidePct = false }: { items: Ingredient[]; label: string; lang: Locale; depth?: number; hidePct?: boolean }) {
  return (
    <ul className={depth ? "ingredients ingredients-nested" : "ingredients"}>
      {items.map((i, n) => (
        <li key={n}>
          <span className="ingredient-row">
            <span>{i.text?.replaceAll("_", "")}</span>
            {i.percent_estimate != null && !hidePct && (
              <span className="ingredient-pct num">
                {i.percent_estimate < 0.05 ? `<${(0.1).toLocaleString(lang)}` : i.percent_estimate.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%
                {i.percent_declared != null && <span className="fine"> {label} {i.percent_declared.toLocaleString(lang)}%</span>}
              </span>
            )}
          </span>
          {i.ingredients.length > 0 && <IngredientList items={i.ingredients} label={label} lang={lang} depth={depth + 1} hidePct={hidePct} />}
        </li>
      ))}
    </ul>
  );
}

function Alternatives({ name, commodity, result, t, lang }: { name: string; commodity: string; result: Substitutes; t: Dictionary["product"]; lang: Locale }) {
  return (
    <div className="stack">
      <h3>{t.lessOf(name.toLowerCase())}</h3>
      {result.substitutes.length === 0 ? (
        <p className="small muted">{result.note}</p>
      ) : (
        <ul className="alt-list">
          {result.substitutes.map((s) => (
            <li key={s.code}>
              <Link prefetch={false} href={path(lang, `/products/${s.code}`)} className="alt-name">{s.name ?? s.code}</Link>
              {s.brands && <span className="sub">{s.brands}</span>}
              <span className="alt-figures num">
                <span style={{ color: `var(--${commodity})` }}>{s.exposure_pct.toFixed(0)}% {name.toLowerCase()}</span>
                <span className="down">{t.points(s.exposure_drop_pp.toFixed(0), name.toLowerCase())}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// The tab says what the page is: the product's name, or "404" for an unknown barcode like the other 404 (QA2-10).
// getProduct is fetched again by the page; Next deduplicates the identical request.
export async function generateMetadata(props: PageProps<"/[lang]/products/[code]">): Promise<Metadata> {
  const { code, lang } = await props.params;
  const product = await getProduct(code, asLocale(lang));
  return { title: product ? `${product.name ?? product.code} · FoodChain AI` : "404 · FoodChain AI" };
}

export default async function ProductPage(props: PageProps<"/[lang]/products/[code]">) {
  const { code, lang: rawLang } = await props.params;
  const lang = asLocale(rawLang);
  const t = dictionary(lang).product;
  const tw = dictionary(lang).watch;
  const watchResult = (await props.searchParams).watch;
  // Two rounds of parallel calls instead of five in a row (slow pages on cold starts). Round 1: everything that only
  // needs the barcode. Round 2: alternatives for the commodities the product actually contains, and your watches.
  const [product, exposure, login, user] = await Promise.all([
    getProduct(code, lang), getProductExposure(code, SHOCK, lang), authConfig(), currentUser(),
  ]);
  if (!product) return <NotFoundView lang={lang} />;
  const exposed = exposure?.commodities ?? [];
  const [alternativesRaw, watches] = await Promise.all([
    Promise.all(exposed.map(async (c) => ({
      id: c.commodity, name: commodityName(lang, c.commodity, c.name), result: await getSubstitutes(code, c.commodity, lang),
    }))),
    user ? getMyWatches(user.token) : Promise.resolve([]),
  ]);
  const alternatives = alternativesRaw.filter(
    (a): a is { id: string; name: string; result: Substitutes } => a.result !== null && a.result.exposure_pct > 0);
  const here = path(lang, `/products/${code}`);
  const headline = exposed.find((c) => c.estimated_price_change_pct !== null) ?? null;
  const maxExposure = Math.max(1, ...exposed.map((c) => c.exposure_pct));
  const category = product.categories.at(-1) ?? null;

  return (
    <main className="page">
      <section className="split">
        <div className="head">
          <Link prefetch={false} href={path(lang, "/search")} className="small muted">{t.products}</Link>
          <h1>{product.name ?? product.code}</h1>
          <p className="lead">
            {[product.brands, category].filter(Boolean).join(", ") || t.unbranded}
          </p>
          <div className="row">
            {product.nutriscore && (
              <span className="row small" style={{ gap: 8 }}>
                <span className={`nutri nutri-${product.nutriscore}`}>{product.nutriscore.toUpperCase()}</span>
                Nutri-Score
              </span>
            )}
            {product.nova_group && <span className="pill">NOVA {product.nova_group}</span>}
            <span className="fine">{t.barcode(product.code)}</span>
          </div>
          <Link prefetch={false} className="btn" href={path(lang, `/copilot?code=${product.code}`)} style={{ alignSelf: "flex-start" }}>{t.reformulate}</Link>
        </div>

        <div className="stack">
          {headline ? (
            <div className="tag" aria-label="Estimated shelf-price change">
              <span className="tag-name">{t.ifRises(headline.name.toLowerCase(), SHOCK)}</span>
              <span className="tag-price">
                {pct(headline.estimated_price_change_pct!, lang)}
                <small>{t.inMonths(exposure!.horizon_months)}</small>
              </span>
              <span className="tag-foot">
                <span>{t.shareOf(headline.exposure_pct.toFixed(0), headline.name.toLowerCase())}</span>
                <Link prefetch={false} href={path(lang, `/scenario?commodity=${headline.commodity}&shock=${SHOCK}`)}><b>{t.tryShock}</b></Link>
              </span>
              {exposed.length > 1 && <span className="fine">{t.headlineWhy}</span>}
            </div>
          ) : exposed.length > 0 ? (
            <p className="note">{t.notReliable(new Intl.ListFormat(lang, { type: "conjunction" }).format(exposed.map((c) => c.name.toLowerCase())), exposed.length > 1)}</p>
          ) : (
            <p className="note">{exposure?.unreadable ? t.unreadable : t.none}</p>
          )}

          {exposed.length > 0 && (
            <div className="panel">
              <div className="panel-head">
                <h3>{t.content}</h3>
                <span className="fine">{t.shareWhole}</span>
              </div>
              <div className="bars">
                {exposed.map((c) => (
                  <div className="bar-row" key={c.commodity}>
                    <span className="bar-label">{c.name}</span>
                    <span className="bar-track">
                      <span className="bar-fill" style={{ width: `${(c.exposure_pct / maxExposure) * 100}%`, background: `var(--${c.commodity})` }} />
                    </span>
                    <span className="bar-value">{c.exposure_pct.toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%</span>
                  </div>
                ))}
              </div>
              <p className="fine">{t.contentNote}</p>
            </div>
          )}

          {login.enabled && exposed.length > 0 && (
            <div className="panel" id="watch">
              <div className="panel-head">
                <h3>{tw.title}</h3>
              </div>
              {watchResult === "added" && <p className="note">{tw.added}</p>}
              {watchResult === "removed" && <p className="note">{tw.removed}</p>}
              {watchResult === "error" && <p className="note">{tw.error}</p>}
              {!user ? (
                <div className="stack">
                  <p className="small muted">{tw.login}</p>
                  { }
                  <a className="btn" style={{ alignSelf: "flex-start" }}
                     href={`/auth/login?returnTo=${encodeURIComponent(here)}`}>{tw.loginButton}</a>
                </div>
              ) : (
                exposed.map((c) => {
                  const watching = watches.some((w) => w.commodity === c.commodity);
                  const name = c.name.toLowerCase();
                  return (
                    <form key={c.commodity} className="watch-row" method="post" action="/api/watch">
                      <input type="hidden" name="commodity" value={c.commodity} />
                      <input type="hidden" name="threshold" value="10" />
                      <input type="hidden" name="back" value={here} />
                      <span className="small">{watching ? tw.watching(name) : tw.rule(name, 10)}</span>
                      {watching ? (
                        <button className="btn btn-quiet" name="action" value="remove">{tw.stop}</button>
                      ) : (
                        <button className="btn" name="action" value="add">{tw.watch}</button>
                      )}
                    </form>
                  );
                })
              )}
              <p className="fine">{tw.note}</p>
            </div>
          )}
        </div>
      </section>

      <section className="cols">
        <div className="panel">
          <div className="panel-head">
            <h3>{t.ingredients}</h3>
            <span className="fine">{t.estShare}</span>
          </div>
          <IngredientList items={product.ingredients} label={t.label} lang={lang} hidePct={exposure?.unreadable} />
          {/* QA-37: a label figure far from the estimate is usually a group claim or a misread, so say which we use */}
          {product.ingredients.some((i) => i.percent_declared != null && i.percent_estimate != null
            && Math.abs(i.percent_declared - i.percent_estimate) > 5) && <p className="fine">{t.labelGap}</p>}
        </div>

        <div className="panel">
          <div className="panel-head">
            <h3>{t.alternatives}</h3>
            <span className="fine">{t.sameCategory}</span>
          </div>
          {alternatives.length > 0 ? (
            alternatives.map((a) => <Alternatives key={a.id} name={a.name} commodity={a.id} result={a.result} t={t} lang={lang} />)
          ) : (
            <p className="small muted">{exposure?.unreadable ? t.unreadableSwap : t.nothingToSwap}</p>
          )}
        </div>
      </section>

      {Object.keys(product.nutrition_100g).length > 0 && (
        <section className="panel">
          <div className="panel-head">
            <h3>{t.nutrition}</h3>
          </div>
          <div className="nutrition">
            {nutrientsInOrder(product.nutrition_100g).map(([name, value]) => (
              <div key={name} className="stack" style={{ gap: 0 }}>
                <span className="display num" style={{ fontSize: "1.6rem" }}>{value.toLocaleString(lang, { maximumFractionDigits: name === "salt" ? 2 : name === "energy-kcal" ? 0 : 1 })}</span>
                <span className="fine">{t.nutrients[name] ?? `${name.replaceAll("-", " ")}${name === "energy-kcal" ? "" : " (g)"}`}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
