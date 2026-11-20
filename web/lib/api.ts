import type { Locale } from "./i18n";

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

// `lang` asks the API for product data (names, ingredients, categories) in that language; brands stay as they are.
function withLang(path: string, lang?: Locale): string {
  return lang ? `${path}${path.includes("?") ? "&" : "?"}lang=${lang}` : path;
}

async function getJson<T>(path: string, lang?: Locale): Promise<T | null> {
  const response = await fetch(`${API_URL}${withLang(path, lang)}`, { cache: "no-store" });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`API ${path}: HTTP ${response.status}`);
  return response.json();
}

export async function searchProducts(q: string, lang?: Locale): Promise<ProductSummary[]> {
  const data = await getJson<{ results: ProductSummary[] }>(
    `/products/search?q=${encodeURIComponent(q)}&limit=30`, lang,
  );
  return data?.results ?? [];
}

export function getProduct(code: string, lang?: Locale): Promise<Product | null> {
  return getJson<Product>(`/products/${encodeURIComponent(code)}`, lang);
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

export async function runScenario(commodity: string, shockPct: number, lang?: Locale): Promise<Scenario | null> {
  const response = await fetch(`${API_URL}${withLang("/scenario", lang)}`, {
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

export function getSubstitutes(code: string, commodity: string, lang?: Locale): Promise<Substitutes | null> {
  return getJson<Substitutes>(
    `/products/${encodeURIComponent(code)}/substitutes?commodity=${encodeURIComponent(commodity)}&limit=5`, lang,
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

// FoodChain Radar (api/radar.py): world prices, the Spanish shelf index, exposure and supply risk per commodity.
export type MonthValue = { date: string; value: number };

export type SupplyRisk = {
  iso3: string;
  name: string;
  year: number;
  bad_harvest_probability: number;
  world_share_pct?: number;
  lat: number | null;
  lon: number | null;
};

export type RadarCommodity = {
  id: string;
  name: string;
  price: {
    latest_month: string;
    value: number;
    unit: string;
    change_1m_pct: number | null;
    change_12m_pct: number | null;
    history: MonthValue[];
  };
  retail: {
    code: string;
    label: string;
    latest_month: string | null;
    change_12m_pct: number | null;
    history: MonthValue[];
  };
  exposed_products: number;
  price_model_reliable: boolean;
  long_run_elasticity: number | null;
  supply_risk: SupplyRisk[] | null;
};

export type Radar = { as_of: string | null; commodities: RadarCommodity[] };

export type Backtest = {
  commodity: string;
  name?: string;
  months: { date: string; actual: number | null; model: number | null; world: number | null }[];
  through?: string;
  actual_change_pct?: number;
  model_change_pct?: number;
  world_change_pct?: number | null;
  test_mae_pp?: number | null;
  best_baseline_mae_pp?: number | null;
  price_model_reliable?: boolean;
  note?: string;
};

export type Risk = {
  countries: (SupplyRisk & { commodity: string })[];
  model: { auc: number | null; baselines_auc: Record<string, number>; drivers: Record<string, number> } | null;
};

export async function getRadar(lang?: Locale): Promise<Radar> {
  return (await getJson<Radar>("/radar", lang)) ?? { as_of: null, commodities: [] };
}

export function getBacktest(commodity: string): Promise<Backtest | null> {
  return getJson<Backtest>(`/commodities/${encodeURIComponent(commodity)}/backtest`);
}

export async function getRisk(): Promise<Risk> {
  return (await getJson<Risk>("/risk")) ?? { countries: [], model: null };
}

// "2026-09" -> "Sep 2026"; "2026-09" -> "Sep '26" (short)
export function monthLabel(month: string, short = false, lang: Locale = "en"): string {
  const [y, m] = month.split("-").map(Number);
  const name = new Date(Date.UTC(y, m - 1, 1)).toLocaleString(lang, { month: "short", timeZone: "UTC" }).replace(".", "");
  return short ? `${name} '${String(y).slice(2)}` : `${name} ${y}`;
}

// 5.142 EUR/kg -> "€5.14"; 301.4 EUR/mt -> "€301"
export function euro(value: number, lang: Locale = "en"): string {
  const n = value >= 100 ? Math.round(value).toLocaleString(lang) : value.toLocaleString(lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return lang === "es" ? `${n} €` : `€${n}`;
}

// +3.4% / -1.2% in either language (Spanish uses a decimal comma)
export function pct(value: number | null, lang: Locale = "en", digits = 1): string {
  if (value === null || value === undefined) return "n/a";
  const n = Math.abs(value).toLocaleString(lang, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return `${value > 0 ? "+" : value < 0 ? "−" : ""}${n}%`;
}

// "EUR/kg" -> "/kg", "EUR/mt" -> "/t"
export function perUnit(unit: string): string {
  return unit.replace(/^EUR/, "").replace("/mt", "/t");
}

export type ProductExposure = {
  code: string;
  shock_pct: number;
  horizon_months: number;
  commodities: {
    commodity: string;
    name: string;
    exposure_pct: number;
    declared_share: number | null;
    price_model_reliable: boolean;
    estimated_price_change_pct: number | null;
  }[];
};

export function getProductExposure(code: string, shockPct = 40, lang?: Locale): Promise<ProductExposure | null> {
  return getJson<ProductExposure>(`/products/${encodeURIComponent(code)}/exposure?shock_pct=${shockPct}`, lang);
}

// Reformulation Copilot (C9): POST /copilot/reformulate.
export type RecipeItem = { id: string; name: string; share_pct: number };
export type Reformulation = {
  recipe: RecipeItem[];
  changes: { id: string; name: string; from_pct: number; to_pct: number }[];
  nutri_points: number;
  nutri_grade: string;
  points_gained: number;
  exposure_pct: number | null;
  exposure_cut_pp: number | null;
  constraints: Record<string, boolean>;
  why: string;
};
export type CopilotGoal = "nutriscore" | "exposure" | "both";
export type CopilotResult = {
  product: { code: string; name: string | null; printed_nutriscore: string | null };
  goal: CopilotGoal;
  commodity: string | null;
  original: {
    recipe: RecipeItem[];
    nutri_points: number;
    nutri_grade: string;
    exposure_pct: number | null;
    share_without_nutrient_profile_pct: number;
  };
  reformulations: Reformulation[];
  checks?: Record<string, boolean | string | number>;
  caveats: string[];
  note?: string | null;
};

export async function reformulate(code: string, goal: CopilotGoal, lang?: Locale): Promise<CopilotResult | { error: string }> {
  const response = await fetch(`${API_URL}${withLang("/copilot/reformulate", lang)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, goal, max_results: 3 }),
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    return { error: typeof body.detail === "string" ? body.detail : `The Copilot is unavailable (HTTP ${response.status}).` };
  }
  return response.json();
}

// OFF ingredient names keep allergen markers: "_noisettes_" -> "noisettes"
export function cleanName(name: string): string {
  return name.replaceAll("_", "").trim();
}

// Reformulation Copilot (C9): POST /copilot/reformulate.
export type RecipeItem = { id: string; name: string; share_pct: number };
export type Reformulation = {
  recipe: RecipeItem[];
  changes: { id: string; name: string; from_pct: number; to_pct: number }[];
  nutri_points: number;
  nutri_grade: string;
  points_gained: number;
  exposure_pct: number | null;
  exposure_cut_pp: number | null;
  constraints: Record<string, boolean>;
  why: string;
};
export type CopilotGoal = "nutriscore" | "exposure" | "both";
export type CopilotResult = {
  product: { code: string; name: string | null; printed_nutriscore: string | null };
  goal: CopilotGoal;
  commodity: string | null;
  original: {
    recipe: RecipeItem[];
    nutri_points: number;
    nutri_grade: string;
    exposure_pct: number | null;
    share_without_nutrient_profile_pct: number;
  };
  reformulations: Reformulation[];
  checks?: Record<string, boolean | string | number>;
  caveats: string[];
  note?: string | null;
};

export async function reformulate(code: string, goal: CopilotGoal): Promise<CopilotResult | { error: string }> {
  const response = await fetch(`${API_URL}/copilot/reformulate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code, goal, max_results: 3 }),
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    return { error: typeof body.detail === "string" ? body.detail : `The Copilot is unavailable (HTTP ${response.status}).` };
  }
  return response.json();
}

// OFF ingredient names keep allergen markers: "_noisettes_" -> "noisettes"
export function cleanName(name: string): string {
  return name.replaceAll("_", "").trim();
}
