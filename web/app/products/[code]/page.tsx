import Link from "next/link";
import { notFound } from "next/navigation";
import {
  getCommodities,
  getProduct,
  getSubstitutes,
  tagLabel,
  type Ingredient,
  type Substitutes,
} from "@/lib/api";
import styles from "../../page.module.css";

function percent(i: Ingredient): string {
  if (i.percent_estimate == null) return "";
  const declared = i.percent_declared != null ? ` (label: ${i.percent_declared}%)` : "";
  return `${i.percent_estimate.toFixed(1)}%${declared}`;
}

// Nested list: sub-ingredients under their parent. Estimates are % of the whole product.
function IngredientList({ items }: { items: Ingredient[] }) {
  return (
    <ul className={styles.ingredients}>
      {items.map((i, n) => (
        <li key={n}>
          <span>{i.text}</span> <span className={styles.muted}>{percent(i)}</span>
          {i.ingredients.length > 0 && <IngredientList items={i.ingredients} />}
        </li>
      ))}
    </ul>
  );
}

// "Buy this instead": same category, similar nutrition, clearly less of the commodity (models/substitutes).
function Alternatives({ name, result }: { name: string; result: Substitutes }) {
  return (
    <section>
      <h3>
        {name}: this product is {result.exposure_pct.toFixed(1)}% {name.toLowerCase()}
      </h3>
      {result.substitutes.length === 0 ? (
        <p className={styles.muted}>{result.note}</p>
      ) : (
        <table className={styles.table}>
          <thead>
            <tr>
              <th>Alternative</th>
              <th>{name}</th>
              <th>Less than this product</th>
            </tr>
          </thead>
          <tbody>
            {result.substitutes.map((s) => (
              <tr key={s.code}>
                <td>
                  <Link href={`/products/${s.code}`}>{s.name ?? s.code}</Link>
                  {s.brands && <span className={styles.muted}> · {s.brands}</span>}
                </td>
                <td>{s.exposure_pct.toFixed(1)}%</td>
                <td>−{s.exposure_drop_pp.toFixed(1)} points</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export default async function ProductPage(props: PageProps<"/products/[code]">) {
  const { code } = await props.params;
  const product = await getProduct(code);
  if (!product) notFound();
  // One box per commodity the product contains (the API says when it contains none).
  const commodities = await getCommodities();
  const alternatives = (
    await Promise.all(commodities.map(async (c) => ({ name: c.name, result: await getSubstitutes(code, c.id) })))
  ).filter((a): a is { name: string; result: Substitutes } => a.result !== null && a.result.exposure_pct > 0);

  return (
    <main className={styles.main}>
      <Link href="/">← FoodChain AI</Link>
      <h1>{product.name ?? product.code}</h1>
      <p className={styles.muted}>
        {[product.brands, tagLabel(product.categories.at(-1) ?? null), `barcode ${product.code}`]
          .filter(Boolean)
          .join(" · ")}
      </p>
      <p>
        {product.nutriscore && <span className={styles.badge}>Nutri-Score {product.nutriscore.toUpperCase()}</span>}
        {product.nova_group && <span className={styles.badge}>NOVA {product.nova_group}</span>}
      </p>

      <h2>Ingredients</h2>
      <p className={styles.muted}>
        % = Open Food Facts estimate of the share of the whole product; “label” = percentage printed on the pack
        (for sub-ingredients, usually relative to their parent).
      </p>
      <IngredientList items={product.ingredients} />

      {alternatives.length > 0 && (
        <>
          <h2>Less-exposed alternatives</h2>
          <p className={styles.muted}>
            Products in the same category with similar nutrition per 100 g and clearly less of the commodity, so a
            price shock in that commodity should hit them less.
          </p>
          {alternatives.map((a) => (
            <Alternatives key={a.name} name={a.name} result={a.result} />
          ))}
        </>
      )}

      {Object.keys(product.nutrition_100g).length > 0 && (
        <>
          <h2>Nutrition per 100 g</h2>
          <table className={styles.table}>
            <tbody>
              {Object.entries(product.nutrition_100g).map(([name, value]) => (
                <tr key={name}>
                  <td>{name.replaceAll("-", " ")}</td>
                  <td>{value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </main>
  );
}
