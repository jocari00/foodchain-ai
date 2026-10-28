// Calls to the FastAPI backend. Runs on the server (Server Components), so API_URL is not public.

// Where the FastAPI backend lives. Set API_URL in production (e.g. on Vercel).
export const API_URL = process.env.API_URL ?? "http://localhost:8000";

export type ProductSummary = {
  code: string;
  name: string | null;
  brands: string | null;
  category: string | null;
  nutriscore: string | null;
};

export type Ingredient = {
  text: string | null;
  id: string | null;
  percent_estimate: number | null;
  percent_declared: number | null;
  ingredients: Ingredient[];
};

export type Product = {
  code: string;
  name: string | null;
  brands: string | null;
  categories: string[];
  nutriscore: string | null;
  nova_group: number | null;
  ingredients_text: string | null;
  ingredients: Ingredient[];
  nutrition_100g: Record<string, number>;
};

async function getJson<T>(path: string): Promise<T | null> {
  const response = await fetch(`${API_URL}${path}`, { cache: "no-store" });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`API ${path}: HTTP ${response.status}`);
  return response.json();
}

export async function searchProducts(q: string): Promise<ProductSummary[]> {
  const data = await getJson<{ results: ProductSummary[] }>(
    `/products/search?q=${encodeURIComponent(q)}&limit=30`,
  );
  return data?.results ?? [];
}

export function getProduct(code: string): Promise<Product | null> {
  return getJson<Product>(`/products/${encodeURIComponent(code)}`);
}

// "en:chocolate-spreads" -> "chocolate spreads"
export function tagLabel(tag: string | null): string {
  return tag ? tag.replace(/^[a-z]{2}:/, "").replaceAll("-", " ") : "";
}
