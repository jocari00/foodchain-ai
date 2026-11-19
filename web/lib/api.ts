// Calls to the FastAPI backend. Runs on the server (Server Components), so API_URL is not public.

// Where the FastAPI backend lives. Set API_URL in production (e.g. on Vercel).
// Trailing slash removed: Lambda function URLs end with "/", which would give "//products".
export const API_URL = (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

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

export type Commodity = {
  id: string;
  name: string;
  exposed_products: number;
  price_model_reliable: boolean;
  retail_category: string;
};

export type ScenarioProduct = {
  code: string;
  name: string | null;
  brands: string | null;
  category: string | null;
  exposure_pct: number;
  declared_share: number;
  estimated_price_change_pct: number | null;
};

export type Scenario = {
  commodity: string;
  name: string;
  shock_pct: number;
  horizon_months: number;
  category: {
    retail_index: string;
    label: string;
    typical_exposure_pct: number | null;
    price_model_reliable: boolean;
    impact_pct: number | null;
    impact_path_pct: number[] | null;
    long_run_elasticity: number | null;
  };
  exposed_products: number;
  products: ScenarioProduct[];
  note: string;
};

export async function getCommodities(): Promise<Commodity[]> {
  const data = await getJson<{ commodities: Commodity[] }>("/commodities");
  return data?.commodities ?? [];
}

export async function runScenario(commodity: string, shockPct: number): Promise<Scenario | null> {
  const response = await fetch(`${API_URL}/scenario`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ commodity, shock_pct: shockPct, limit: 50 }),
    cache: "no-store",
  });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`API /scenario: HTTP ${response.status}`);
  return response.json();
}

// +3.4% / -1.2%
export function signedPct(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;
}

export type Substitute = {
  code: string;
  name: string | null;
  brands: string | null;
  exposure_pct: number;
  exposure_drop_pp: number;
  nutrition_distance: number;
};

export type Substitutes = {
  code: string;
  commodity: string;
  exposure_pct: number;
  category: string | null;
  substitutes: Substitute[];
  note: string | null;
};

export function getSubstitutes(code: string, commodity: string): Promise<Substitutes | null> {
  return getJson<Substitutes>(
    `/products/${encodeURIComponent(code)}/substitutes?commodity=${encodeURIComponent(commodity)}&limit=5`,
  );
}

// The agent (C10): POST /agent/chat. The browser calls our route app/api/chat, which forwards here.
export type ChatTurn = { role: "user" | "assistant"; content: string };

export type AgentToolCall = {
  tool: string;
  args: Record<string, unknown> | null;
  ok: boolean;
  result: unknown;
};

export type AgentReply = {
  answer: string;
  tool_calls: AgentToolCall[];
  steps: number;
  stopped: "answered" | "step_limit";
  model: string;
};
