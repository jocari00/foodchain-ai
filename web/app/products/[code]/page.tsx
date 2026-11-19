import Link from "next/link";
import { notFound } from "next/navigation";
import {
  getCommodities,
  getProduct,
  getProductExposure,
  getSubstitutes,
  signedPct,
  tagLabel,
  type Ingredient,
  type Substitutes,
} from "@/lib/api";

// One product: what it is made of, how exposed it is to each commodity, what a world price shock would do to its
// shelf price, and less-exposed alternatives in the same category.

const SHOCK = 40;

function IngredientList({ items, depth = 0 }: { items: Ingredient[]; depth?: number }) {
  return (
    <ul className={depth ? "ingredients ingredients-nested" : "ingredients"}>
      {items.map((i, n) => (
        <li key={n}>
          <span className="ingredient-row">
            <span>{i.text?.replaceAll("_", "")}</span>
            {i.percent_estimate != null && (
              <span className="ingredient-pct num">
                {i.percent_estimate.toFixed(1)}%
                {i.percent_declared != null && <span className="fine"> label {i.percent_declared}%</span>}
              </span>
            )}
          </span>
          {i.ingredients.length > 0 && <IngredientList items={i.ingredients} depth={depth + 1} />}
        </li>
      ))}
    </ul>
  );
}

function Alternatives({ name, commodity, result }: { name: string; commodity: string; result: Substitutes }) {
  return (
    <div className="stack">
      <h3>
        Less {name.toLowerCase()}, same kind of product
      </h3>
      {result.substitutes.length === 0 ? (
        <p className="small muted">{result.note}</p>
      ) : (
        <ul className="alt-list">
          {result.substitutes.map((s) => (
            <li key={s.code}>
              <Link href={`/products/${s.code}`} className="alt-name">{s.name ?? s.code}</Link>
              {s.brands && <span className="sub">{s.brands}</span>}
              <span className="alt-figures num">
                <span style={{ color: `var(--${commodity})` }}>{s.exposure_pct.toFixed(0)}% {name.toLowerCase()}</span>
                <span className="down">−{s.exposure_drop_pp.toFixed(0)} points</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default async function ProductPage(props: PageProps<"/products/[code]">) {
  const { code } = await props.params;
  const product = await getProduct(code);
  if (!product) notFound();
  const [commodities, exposure] = await Promise.all([getCommodities(), getProductExposure(code, SHOCK)]);
  const alternatives = (
    await Promise.all(commodities.map(async (c) => ({ id: c.id, name: c.name, result: await getSubstitutes(code, c.id) })))
  ).filter((a): a is { id: string; name: string; result: Substitutes } => a.result !== null && a.result.exposure_pct > 0);

  const exposed = exposure?.commodities ?? [];
  const headline = exposed.find((c) => c.estimated_price_change_pct !== null) ?? null;
  const maxExposure = Math.max(1, ...exposed.map((c) => c.exposure_pct));
  const category = tagLabel(product.categories.at(-1) ?? null);

  return (
    <main className="page">
      <section className="split">
        <div className="head">
          <Link href="/search" className="small muted">Products</Link>
          <h1>{product.name ?? product.code}</h1>
          <p className="lead">
            {[product.brands, category].filter(Boolean).join(", ") || "Unbranded"}
          </p>
          <div className="row">
            {product.nutriscore && (
              <span className="row small" style={{ gap: 8 }}>
                <span className={`nutri nutri-${product.nutriscore}`}>{product.nutriscore.toUpperCase()}</span>
                Nutri-Score
              </span>
            )}
            {product.nova_group && <span className="pill">NOVA {product.nova_group}</span>}
            <span className="fine">Barcode {product.code}</span>
          </div>
          <Link className="btn" href={`/copilot?code=${product.code}`} style={{ alignSelf: "flex-start" }}>Reformulate this product</Link>
        </div>

        <div className="stack">
          {headline ? (
            <div className="tag" aria-label="Estimated shelf-price change">
              <span className="tag-name">If world {headline.name.toLowerCase()} rises {SHOCK}%</span>
              <span className="tag-price">
                {signedPct(headline.estimated_price_change_pct!)}
                <small>in {exposure!.horizon_months} months</small>
              </span>
              <span className="tag-foot">
                <span>{headline.exposure_pct.toFixed(0)}% of this product is {headline.name.toLowerCase()}</span>
                <Link href={`/scenario?commodity=${headline.commodity}&shock=${SHOCK}`}><b>Try another shock</b></Link>
              </span>
            </div>
          ) : exposed.length > 0 ? (
            <p className="note">
              This product contains {exposed.map((c) => c.name.toLowerCase()).join(" and ")}, but our price models for
              {exposed.length > 1 ? " them" : " it"} are not reliable enough to estimate a shelf-price change.
            </p>
          ) : (
            <p className="note">No cocoa, coffee, sugar, wheat or sunflower oil found in this product&rsquo;s ingredients.</p>
          )}

          {exposed.length > 0 && (
            <div className="panel">
              <div className="panel-head">
                <h3>Commodity content</h3>
                <span className="fine">Share of the whole product</span>
              </div>
              <div className="bars">
                {exposed.map((c) => (
                  <div className="bar-row" key={c.commodity}>
                    <span className="bar-label">{c.name}</span>
                    <span className="bar-track">
                      <span className="bar-fill" style={{ width: `${(c.exposure_pct / maxExposure) * 100}%`, background: `var(--${c.commodity})` }} />
                    </span>
                    <span className="bar-value">{c.exposure_pct.toFixed(1)}%</span>
                  </div>
                ))}
              </div>
              <p className="fine">
                From the ingredient list: percentages printed on the label where there are any, Open Food Facts estimates
                otherwise.
              </p>
            </div>
          )}
        </div>
      </section>

      <section className="cols">
        <div className="panel">
          <div className="panel-head">
            <h3>Ingredients</h3>
            <span className="fine">Estimated share of the product</span>
          </div>
          <IngredientList items={product.ingredients} />
        </div>

        <div className="panel">
          <div className="panel-head">
            <h3>Alternatives</h3>
            <span className="fine">Same category, similar nutrition</span>
          </div>
          {alternatives.length > 0 ? (
            alternatives.map((a) => <Alternatives key={a.id} name={a.name} commodity={a.id} result={a.result} />)
          ) : (
            <p className="small muted">Nothing to swap: this product contains none of the commodities we track.</p>
          )}
        </div>
      </section>

      {Object.keys(product.nutrition_100g).length > 0 && (
        <section className="panel">
          <div className="panel-head">
            <h3>Nutrition per 100 g</h3>
          </div>
          <div className="nutrition">
            {Object.entries(product.nutrition_100g).map(([name, value]) => (
              <div key={name} className="stack" style={{ gap: 0 }}>
                <span className="display num" style={{ fontSize: "1.6rem" }}>{value}</span>
                <span className="fine">{name.replaceAll("-", " ")}{name === "energy-kcal" ? "" : " (g)"}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}
