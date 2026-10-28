import Link from "next/link";
import { notFound } from "next/navigation";
import { getProduct, tagLabel, type Ingredient } from "@/lib/api";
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

export default async function ProductPage(props: PageProps<"/products/[code]">) {
  const { code } = await props.params;
  const product = await getProduct(code);
  if (!product) notFound();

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
