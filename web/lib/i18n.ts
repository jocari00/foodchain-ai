// Interface text in English (default) and Spanish. Product data (names, ingredients, categories) comes translated from
// the API (`?lang=`); brands are never translated. Every page gets `t = dictionary(lang)` and builds links with `path()`.

export const LOCALES = ["en", "es"] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = "en";

// How the backtest's model figure compares with what really happened (QA-2): the caption must follow the numbers.
export type BacktestVerdict = "close" | "under" | "over" | "wrong";

export function backtestVerdict(model: number, actual: number): BacktestVerdict {
  const gap = Math.abs(model - actual);
  if (gap <= Math.max(2, 0.25 * Math.abs(actual))) return "close"; // within 2 points or a quarter of the real move
  // The real months went the other way (a figure under 1 point is "no move", not a direction).
  if (Math.min(Math.abs(model), Math.abs(actual)) >= 1 && Math.sign(model) !== Math.sign(actual)) return "wrong";
  return Math.abs(model) < Math.abs(actual) ? "under" : "over";
}

export function isLocale(value: string): value is Locale {
  return (LOCALES as readonly string[]).includes(value);
}

/** path("es", "/scenario?commodity=cocoa") -> "/es/scenario?commodity=cocoa" */
export function path(lang: Locale, to: string): string {
  return `/${lang}${to === "/" ? "" : to}`;
}

const en = {
  meta: { description: "How world commodity prices reach supermarket shelves in Spain, product by product." },
  nav: { radar: "Radar", shocks: "Price shocks", products: "Products", risk: "Harvest risk", copilot: "Reformulate", ask: "Ask",
    home: "FoodChain AI home", main: "Main", language: "Language" },
  ticker: { loading: "Loading world prices", unavailable: "World prices are unavailable right now", period: "vs last month" },
  auth: { login: "Log in", logout: "Log out" },
  watch: {
    title: "Price alerts", login: "Log in to get an e-mail when a commodity in this product jumps",
    loginButton: "Log in to watch",
    rule: (name: string, pct: number) => `Alert me when world ${name} rises ${pct}% or more in a month`,
    watch: "Watch", watching: (name: string) => `You're watching ${name}`, stop: "Stop watching",
    added: "Done: you'll get an e-mail when the monthly price refresh crosses your threshold.",
    removed: "Watch removed.", error: "That didn't work. Log in again and retry.",
    note: "Checked after every monthly price refresh. Your e-mail is only used for these alerts.",
  },
  error: { title: "The data service is not answering.",
    body: "It may be waking up after a quiet period, which takes about half a minute. Try again in a moment.",
    retry: "Try again" },
  notFound: { title: "This page doesn't exist.",
    body: "The link may be wrong, or the product isn't in our Open Food Facts data for Spain. Search for it, or go back to the Radar.",
    search: "Search products", home: "Back to the Radar" },
  footer: { sources: "World prices: World Bank Pink Sheet, in euros. Shelf prices: Eurostat HICP for Spain. Products: Open Food Facts. Estimates, not forecasts." },
  search: { placeholder: "Search a product or brand", button: "Search", label: "Search products",
    title: "Find a product", titleQuery: (q: string) => `Products matching “${q}”`,
    lead: "Open a product to see its commodity content, what a world price shock would do to its price, and alternatives with less exposure.",
    tooShort: "Type at least two letters.",
    none: (q: string) => `Nothing found for “${q}”. Try the brand (Nocilla), a shorter word (galleta) or the Spanish name.`,
    count: (n: number, capped = false) => capped ? `First ${n} products` : `${n} product${n === 1 ? "" : "s"}`, source: "From Open Food Facts, products sold in Spain",
    popular: "Popular searches" },
  radar: {
    headline: (times: string, year: string, shelf: number) => `World cocoa hit ${times} its ${year} price. Chocolate on Spanish shelves rose ${shelf}%.`,
    headlineFallback: "How world commodity prices reach the supermarket shelf.",
    times: ["", "", "twice", "three times", "four times", "five times", "six times"], timesN: (x: string) => `${x} times`,
    lead: (n: string) => `FoodChain AI links products on Spanish shelves to the cocoa, coffee, sugar, wheat and sunflower oil inside them (${n} product–commodity links), and estimates how much of a world price shock ends up in the price you pay.`,
    tryIt: "Try nocilla, galletas, café molido or pan de molde.",
    chartTitle: (start: string) => `Cocoa, ${start} = 100`, chartIndex: "Cocoa, index",
    now: (w: string, s: string) => `Now: world ${w}, shelf ${s}`,
    worldCocoa: "World cocoa price (EUR)", shelfChocolate: "Chocolate on Spanish shelves", shelfChocolateSource: "Chocolate on Spanish shelves (Eurostat)",
    noData: "Price data is not loaded yet.",
    pricesTitle: (month: string) => `World prices, ${month}`, pricesTitleBare: "World prices", openTag: "Open a commodity to simulate a price shock.", price: "Price", months24: "Last 24 months", products: "Products",
    tagAria: (name: string) => `${name}: open price shock scenario`, months12: "12 months", productsN: (n: string) => `${n} products`,
    followed: "Has the shelf followed?", last12: "Last 12 months", commodity: "Commodity", world: "World price", shelf: "Shelf price",
    model: "Price model", tested: "Tested, used", exposureOnly: "Exposure only",
    testedNote: "“Tested, used”: the pass-through model beat every simple baseline on 2024–2026 data, so scenarios show a price estimate. Otherwise they show which products are exposed, without a price.",
    harvest: "Cocoa harvest risk", climateModel: "Climate model",
    kpiCocoa: "World cocoa price", kpiShelf: "Chocolate on Spanish shelves", kpiLinks: "Product–commodity links",
    kpiLinksFoot: "5 commodities, Open Food Facts Spain", kpiHarvest: "Bad cocoa harvest risk",
    kpiHarvestFoot: (name: string, year: number) => `${name}, ${year} harvest (not yet in our FAOSTAT data)`,
    harvestNote: (year: number) => `Chance that the ${year} harvest, not yet in our FAOSTAT data, came in bad: from rainfall, temperature and El Niño.`,
    askTitle: "Ask in plain language",
    askQuestion: "How much would Nutella cost if cocoa rose 40%?",
    unitsNote: "Prices as the World Bank quotes them: cocoa, coffee and sugar per kilo; wheat and sunflower oil per tonne.",
    askBody: "“How much would Nutella cost if cocoa rose 40%?” The assistant answers with our models and shows every number’s source.",
  },
  scenario: {
    whatIf: "What if", article: "", by: "", rises: "rises", falls: "falls", changes: "changes", commodity: "Commodity", sliderLabel: "World price change in percent",
    noPriceHint: "No price estimate for this commodity (see below), so the size of the shock doesn't change this page.",
    recalculating: "Recalculating…", sliderHint: "A permanent change in the world price, in euros. Drag to try another shock.",
    unknown: (c: string) => `There is no commodity called “${c}”. Pick one from the list above.`,
    inSpain: (label: string) => `${label} in Spain`,
    impact: (months: number, verb: string, shock: number) => `on the shelf after ${months} months, if the world price ${verb} ${shock}% and stays there.`,
    rise: "rises", fall: "falls", now: "now",
    pathName: "Cumulative shelf-price change",
    typical: (name: string, pct: string) => `Typical ${name} content in this category: ${pct}%. Each product below is scaled by its own content.`,
    pathNote: "The month-by-month path is the model's raw estimate: with about 140 monthly points behind it, early months can move against the final direction. Read the 12-month figure, not the shape.",
    unreliable: (name: string) => `Our price model for ${name} did not beat simple baselines on 2024–2026 data, so we show which products contain it, but no price estimate. That is a finding, not a gap: other costs (energy, wages, the other ingredients) move these shelf prices more than the world price of this commodity.`,
    backtestTitle: "Would the model have seen 2024 coming?", backtestRange: (to: string) => `Dec 2023 = 100, to ${to}`,
    worldPrice: (name: string) => `World ${name} price`, shelfActual: "Shelf price, actual", shelfModel: "Shelf price, our model",
    backtestText: (model: string, actual: string, verdict: BacktestVerdict) => `Trained only on 2015–2023, then run month by month with the real world prices. It predicted ${model} against an actual ${actual}: ${{
      close: "close to what happened.",
      under: "it gets the direction right and underestimates a shock bigger than anything in its training years.",
      over: "it gets the direction right but overestimates the move.",
      wrong: "it got the direction wrong: the real months went the other way.",
    }[verdict]}`,
    noBacktest: "No backtest for this commodity yet.",
    mostExposed: (name: string) => `Products with the most ${name}`, atLeast: (n: string, shown: number) => `${n} products contain at least 1%; the ${shown} with the most are listed`,
    product: "Product", content: (name: string) => `${name} content`, shelfPrice: "Shelf price",
  },
  product: {
    products: "Products", unbranded: "Unbranded", barcode: (c: string) => `Barcode ${c}`, reformulate: "Reformulate this product",
    ifRises: (name: string, shock: number) => `If world ${name} rises ${shock}%`, inMonths: (m: number) => `in ${m} months`,
    shareOf: (pct: string, name: string) => `${pct}% of this product is ${name}`, tryShock: "Try another shock",
    notReliable: (names: string, many: boolean) => `This product contains ${names}, but our price models for ${many ? "them" : "it"} are not reliable enough to estimate a shelf-price change.`,
    none: "No cocoa, coffee, sugar, wheat or sunflower oil found in this product’s ingredients.",
    content: "Commodity content", shareWhole: "Share of the whole product",
    contentNote: "From the ingredient list: percentages printed on the label where there are any, Open Food Facts estimates otherwise. Each bar adds up every ingredient that contains the commodity, including inside compound ingredients, so it can differ slightly from a single row of the list.",
    ingredients: "Ingredients", estShare: "Estimated share of the product", label: "label",
    labelGap: "Label percentages can refer to a group of ingredients (e.g. “cocoa solids at least 30%”) or be misread; we use Open Food Facts’ per-ingredient estimate.",
    alternatives: "Alternatives", sameCategory: "Same category, similar nutrition", lessOf: (name: string) => `Less ${name}, same kind of product`,
    points: (n: string, what: string) => `−${n} pp of ${what}`,
    headlineWhy: "One commodity is shown: the first of this product's commodities with a reliable price estimate.", nothingToSwap: "Nothing to swap: this product contains none of the commodities we track.",
    nutrition: "Nutrition per 100 g", and: " and ",
    nutrients: { "energy-kcal": "energy (kcal)", fat: "fat (g)", "saturated-fat": "saturated fat (g)", carbohydrates: "carbohydrates (g)",
      sugars: "sugars (g)", fiber: "fibre (g)", proteins: "protein (g)", salt: "salt (g)" } as Record<string, string>,
  },
  risk: {
    headline: (country: string, year: number, pct: number) => `${country}’s ${year} cocoa harvest has a ${pct}% chance of being bad.`,
    title: "Harvest risk", notPublished: "The harvest-risk model has not been published yet.",
    lead: "Côte d’Ivoire and Ghana grow over half the world’s cocoa. When their harvest fails, world prices jump and, months later, so does chocolate in Spain. This model reads the weather in both countries to estimate the risk before the official figures are in: the 2025 harvests shown here are not yet in our FAOSTAT data.",
    share: (pct: number) => `About ${pct}% of world cocoa`, gauge: (year: number) => `chance of a bad ${year} harvest`,
    bad: "“Bad” means production more than 10% below the average of the previous five harvests (FAOSTAT).",
    drivers: "What drives the forecast", driversUnit: "Standardised effect on the odds",
    driversNote: "Each bar is the effect of a higher-than-usual value: red raises the chance of a bad harvest, green lowers it. Logistic regression on standardised features.",
    driverNames: { rain_prev: "More rain, previous season", rain_same: "More rain, growing season", temp_prev: "Hotter previous season",
      temp_same: "Hotter growing season", oni_late_prev: "Stronger El Niño, year before", oni_early: "Stronger El Niño, early year",
      prev_anomaly: "Last harvest above 5-yr avg" } as Record<string, string>,
    howGood: "How good is it?", aucUnseen: "AUC on past harvests it never saw", thisModel: "This model",
    baselines: { climatology: "Base rate (how often harvests fail)", el_nino_rule: "El Niño rule of thumb", persistence: "Same as last year" } as Record<string, string>,
    aucNote: "AUC 0.5 is a coin toss and 1.0 is perfect. The model beats the base rate and the El Niño rule, but not yet “same as last year”: a bad harvest tends to follow a bad harvest. We report that rather than hide it. Tested on 50 past country-years (Côte d’Ivoire and Ghana, 2000–2024), 6 of them bad; the base rate and the El Niño rule happen to score the same AUC on them.",
    link: "What a cocoa price shock does to Spanish shelves",
  },
  copilot: {
    title: "Reformulate a product.",
    lead: "Pick a product. The Copilot proposes up to three recipes that keep what every ingredient does (sweetening, binding, fat…), improve the Nutri-Score, and use less of the commodity behind a price shock.",
    tryNutella: "Try it on Nutella",
    goals: { both: "Healthier and less exposed", nutriscore: "Healthier", exposure: "Less exposed" },
    goal: "Goal",
    headlineHealthier: (n: string) => `A healthier ${n}.`, headlineLess: (n: string, c: string) => `${n} with less ${c}.`,
    headlineBoth: (n: string, c: string | null) => `A healthier ${n}${c ? `, with less ${c}` : ""}.`, commodityFallback: "commodity",
    headlineError: (n: string) => `Reformulating ${n}.`,
    today: "Today’s recipe", printed: (g: string) => `Nutri-Score printed on the pack: ${g}`, unknown: "unknown",
    noneValid: "No recipe passed every check for this goal. Try another goal or another product.",
    proposal: (i: number) => `Proposal ${i}`, pointsBetter: (n: number) => `${n} Nutri-Score points better`,
    pointsLess: (n: string, c: string | null) => `${n} points less ${c ?? ""}`,
    ingredient: "Ingredient", todayCol: "Today", proposed: "Proposed", none: "none", removed: "removed",
    flavourNotChecked: "flavour not checked yet",
    checks: { functions_kept: "functions kept", plausible: "plausible", within_shift: "within shift", known_ingredients: "known ingredients" } as Record<string, string>,
    alsoRead: "Also read before using a proposal",
  },
  chat: {
    title: "Ask about any product or price shock.",
    lead: "The assistant answers with our models: product search, commodity content, price scenarios and alternatives. It lists every lookup it made, and says so when a price estimate isn’t reliable. It doesn’t forecast world prices.",
    start: "Start with one of these, or write your own:",
    examples: ["How much would Nutella cost if cocoa rose 40%?", "Which products are most exposed to coffee prices?", "Find me an alternative to Nocilla with less cocoa"],
    thinking: "Checking our models…", placeholder: "Ask about a product or a price shock, in any language", label: "Your question", ask: "Ask",
    raw: "data", stepLimit: ", stopped at the step limit", noTools: "Answered without looking anything up.",
    failed: (tool: string, err: string) => `${tool} failed: ${err}`,
    searched: (q: string, n: number) => `Searched products for “${q}”: ${n} found`, opened: "Opened", listed: "Listed the commodities we track",
    ranShock: "Ran a price shock:", onShelf: (v: string) => ` → ${v} on the shelf`, exposureOnly: " (exposure only)",
    alternatives: (c: string, n: number) => `Looked for alternatives with less ${c}: ${n} found`,
    flavour: (i: string) => `Looked up ingredients with a flavour close to ${i}`,
    mostExposed: "Listed the products with the most", harvest: (c: string) => `Checked the harvest risk for ${c}`,
    functions: (n: number) => `Looked up what ${n} ingredient${n === 1 ? "" : "s"} do in a recipe`,
    reformulated: "Proposed reformulations for",
    unreachable: (e: string) => `Could not reach the assistant: ${e}`,
    error: (d: string) => `The assistant could not answer: ${d}`, errorGeneric: "The assistant could not answer. Try again in a moment.",
  },
};

export type Dictionary = typeof en;

const es: Dictionary = {
  meta: { description: "Cómo llegan los precios mundiales de las materias primas a los lineales de los supermercados en España, producto a producto." },
  nav: { radar: "Radar", shocks: "Choques de precio", products: "Productos", risk: "Riesgo de cosecha", copilot: "Reformular", ask: "Preguntar",
    home: "Inicio de FoodChain AI", main: "Principal", language: "Idioma" },
  ticker: { loading: "Cargando precios mundiales", unavailable: "Los precios mundiales no están disponibles ahora mismo", period: "vs mes anterior" },
  auth: { login: "Iniciar sesión", logout: "Cerrar sesión" },
  watch: {
    title: "Alertas de precio", login: "Inicia sesión para recibir un email cuando se dispare una materia prima de este producto",
    loginButton: "Inicia sesión para vigilar",
    rule: (name, pct) => `Avísame cuando el ${name} mundial suba un ${pct}% o más en un mes`,
    watch: "Vigilar", watching: (name) => `Estás vigilando el ${name}`, stop: "Dejar de vigilar",
    added: "Hecho: recibirás un email cuando la actualización mensual de precios supere tu umbral.",
    removed: "Alerta eliminada.", error: "No ha funcionado. Vuelve a iniciar sesión e inténtalo de nuevo.",
    note: "Se comprueba tras cada actualización mensual de precios. Tu email solo se usa para estas alertas.",
  },
  error: { title: "El servicio de datos no responde.",
    body: "Puede que se esté despertando tras un rato sin uso, lo que tarda unos treinta segundos. Inténtalo de nuevo en un momento.",
    retry: "Reintentar" },
  notFound: { title: "Esta página no existe.",
    body: "Puede que el enlace esté mal o que el producto no esté en nuestros datos de Open Food Facts para España. Búscalo o vuelve al Radar.",
    search: "Buscar productos", home: "Volver al Radar" },
  footer: { sources: "Precios mundiales: Pink Sheet del Banco Mundial, en euros. Precios en el lineal: IPCA de Eurostat para España. Productos: Open Food Facts. Estimaciones, no previsiones." },
  search: { placeholder: "Busca un producto o una marca", button: "Buscar", label: "Buscar productos",
    title: "Encuentra un producto", titleQuery: (q) => `Productos que coinciden con «${q}»`,
    lead: "Abre un producto para ver cuánto contiene de cada materia prima, qué haría un choque de precios mundial con su precio y alternativas menos expuestas.",
    tooShort: "Escribe al menos dos letras.",
    none: (q) => `No hay resultados para «${q}». Prueba con la marca (Nocilla), una palabra más corta (galleta) o el nombre en español.`,
    count: (n, capped = false) => capped ? `Primeros ${n} productos` : `${n} producto${n === 1 ? "" : "s"}`, source: "De Open Food Facts, productos vendidos en España",
    popular: "Búsquedas populares" },
  radar: {
    headline: (times, year, shelf) => `El cacao mundial llegó a ${times} su precio de ${year}. El chocolate en los lineales españoles subió un ${shelf}%.`,
    headlineFallback: "Cómo llegan los precios mundiales de las materias primas al lineal del supermercado.",
    times: ["", "", "el doble de", "el triple de", "cuatro veces", "cinco veces", "seis veces"], timesN: (x) => `${x} veces`,
    lead: (n) => `FoodChain AI relaciona los productos de los lineales españoles con el cacao, el café, el azúcar, el trigo y el aceite de girasol que contienen (${n} vínculos producto–materia prima), y estima cuánto de un choque de precios mundial acaba en lo que pagas.`,
    tryIt: "Prueba nocilla, galletas, café molido o pan de molde.",
    chartTitle: (start) => `Cacao, ${start} = 100`, chartIndex: "Cacao, índice",
    now: (w, s) => `Ahora: mundo ${w}, lineal ${s}`,
    worldCocoa: "Precio mundial del cacao (EUR)", shelfChocolate: "Chocolate en los lineales españoles", shelfChocolateSource: "Chocolate en los lineales españoles (Eurostat)",
    noData: "Los datos de precios aún no están cargados.",
    pricesTitle: (month) => `Precios mundiales, ${month}`, pricesTitleBare: "Precios mundiales", openTag: "Abre una materia prima para simular un choque de precios.", price: "Precio", months24: "Últimos 24 meses", products: "Productos",
    tagAria: (name) => `${name}: abrir el escenario de choque de precios`, months12: "12 meses", productsN: (n) => `${n} productos`,
    followed: "¿Ha seguido el lineal?", last12: "Últimos 12 meses", commodity: "Materia prima", world: "Precio mundial", shelf: "Precio en el lineal",
    model: "Modelo de precios", tested: "Probado, en uso", exposureOnly: "Solo exposición",
    testedNote: "«Probado, en uso»: el modelo de transmisión superó a todas las referencias simples con datos de 2024–2026, así que los escenarios muestran una estimación de precio. Si no, muestran qué productos están expuestos, sin precio.",
    harvest: "Riesgo de cosecha de cacao", climateModel: "Modelo climático",
    kpiCocoa: "Precio mundial del cacao", kpiShelf: "Chocolate en los lineales", kpiLinks: "Vínculos producto–materia prima",
    kpiLinksFoot: "5 materias primas, Open Food Facts España", kpiHarvest: "Riesgo de mala cosecha de cacao",
    kpiHarvestFoot: (name, year) => `${name}, cosecha ${year} (aún no está en nuestros datos de FAOSTAT)`,
    harvestNote: (year) => `Probabilidad de que la cosecha de ${year}, que aún no está en nuestros datos de FAOSTAT, haya sido mala: según lluvia, temperatura y El Niño.`,
    askTitle: "Pregunta con tus palabras",
    askQuestion: "¿Cuánto subiría la Nutella si el cacao sube un 40%?",
    unitsNote: "Precios tal como los publica el Banco Mundial: cacao, café y azúcar por kilo; trigo y aceite de girasol por tonelada.",
    askBody: "«¿Cuánto subiría la Nutella si el cacao sube un 40%?» El asistente responde con nuestros modelos y muestra de dónde sale cada número.",
  },
  scenario: {
    whatIf: "¿Y si", article: "el", by: "un ", rises: "sube", falls: "baja", changes: "cambia", commodity: "Materia prima", sliderLabel: "Cambio del precio mundial en porcentaje",
    noPriceHint: "No hay estimación de precio para esta materia prima (ver abajo), así que el tamaño del choque no cambia esta página.",
    recalculating: "Recalculando…", sliderHint: "Un cambio permanente del precio mundial, en euros. Arrastra para probar otro choque.",
    unknown: (c) => `No hay ninguna materia prima llamada «${c}». Elige una de la lista de arriba.`,
    inSpain: (label) => `${label} en España`,
    impact: (months, verb, shock) => `en el lineal a los ${months} meses, si el precio mundial ${verb} un ${shock}% y se mantiene.`,
    rise: "sube", fall: "baja", now: "hoy",
    pathName: "Cambio acumulado del precio en el lineal",
    typical: (name, pct) => `Contenido típico de ${name} en esta categoría: ${pct}%. Cada producto de abajo se ajusta según su propio contenido.`,
    pathNote: "La trayectoria mes a mes es la estimación bruta del modelo: con unos 140 puntos mensuales detrás, los primeros meses pueden ir en contra de la dirección final. Fíjate en la cifra a 12 meses, no en la forma.",
    unreliable: (name) => `Nuestro modelo de precios para ${name} no superó a las referencias simples con datos de 2024–2026, así que mostramos qué productos lo contienen, pero sin estimar el precio. Es un hallazgo, no un hueco: otros costes (energía, salarios, el resto de ingredientes) mueven estos precios de lineal más que el precio mundial de esta materia prima.`,
    backtestTitle: "¿Habría visto venir el modelo lo de 2024?", backtestRange: (to) => `Dic 2023 = 100, hasta ${to}`,
    worldPrice: (name) => `Precio mundial (${name})`, shelfActual: "Precio en el lineal, real", shelfModel: "Precio en el lineal, nuestro modelo",
    backtestText: (model, actual, verdict) => `Entrenado solo con 2015–2023 y después ejecutado mes a mes con los precios mundiales reales. Predijo ${model} frente a un ${actual} real: ${{
      close: "cerca de lo que pasó.",
      under: "acierta la dirección e infravalora un choque mayor que cualquiera de sus años de entrenamiento.",
      over: "acierta la dirección pero sobrestima el movimiento.",
      wrong: "se equivocó de dirección: los meses reales fueron en sentido contrario.",
    }[verdict]}`,
    noBacktest: "Aún no hay backtest para esta materia prima.",
    mostExposed: (name) => `Productos con más ${name}`, atLeast: (n, shown) => `${n} productos contienen al menos un 1%; se listan los ${shown} con más`,
    product: "Producto", content: (name) => `Contenido de ${name}`, shelfPrice: "Precio en el lineal",
  },
  product: {
    products: "Productos", unbranded: "Sin marca", barcode: (c) => `Código de barras ${c}`, reformulate: "Reformular este producto",
    ifRises: (name, shock) => `Si el ${name} mundial sube un ${shock}%`, inMonths: (m) => `en ${m} meses`,
    shareOf: (pct, name) => `El ${pct}% de este producto es ${name}`, tryShock: "Probar otro choque",
    notReliable: (names, many) => `Este producto contiene ${names}, pero nuestros modelos de precios ${many ? "para ellos" : "para esa materia prima"} no son lo bastante fiables para estimar el cambio de precio.`,
    none: "No hemos encontrado cacao, café, azúcar, trigo ni aceite de girasol en los ingredientes de este producto.",
    content: "Contenido de materias primas", shareWhole: "Parte del producto",
    contentNote: "A partir de la lista de ingredientes: los porcentajes impresos en la etiqueta cuando los hay; si no, estimaciones de Open Food Facts. Cada barra suma todos los ingredientes que contienen la materia prima, también dentro de ingredientes compuestos, así que puede diferir un poco de una fila concreta de la lista.",
    ingredients: "Ingredientes", estShare: "Parte estimada del producto", label: "etiqueta",
    labelGap: "Los porcentajes de la etiqueta pueden referirse a un grupo de ingredientes (p. ej. «cacao: 30% mínimo») o estar mal leídos; usamos la estimación por ingrediente de Open Food Facts.",
    alternatives: "Alternativas", sameCategory: "Misma categoría, nutrición parecida", lessOf: (name) => `Menos ${name}, mismo tipo de producto`,
    points: (n, what) => `−${n} pp de ${what}`,
    headlineWhy: "Se muestra una sola materia prima: la primera de las materias primas de este producto con una estimación de precio fiable.", nothingToSwap: "No hay nada que cambiar: este producto no contiene ninguna de las materias primas que seguimos.",
    nutrition: "Información nutricional por 100 g", and: " y ",
    nutrients: { "energy-kcal": "energía (kcal)", fat: "grasas (g)", "saturated-fat": "grasas saturadas (g)", carbohydrates: "hidratos de carbono (g)",
      sugars: "azúcares (g)", fiber: "fibra (g)", proteins: "proteínas (g)", salt: "sal (g)" },
  },
  risk: {
    headline: (country, year, pct) => `La cosecha de cacao de ${year} en ${country} tiene un ${pct}% de probabilidades de ser mala.`,
    title: "Riesgo de cosecha", notPublished: "El modelo de riesgo de cosecha aún no está publicado.",
    lead: "Costa de Marfil y Ghana cultivan más de la mitad del cacao del mundo. Cuando su cosecha falla, los precios mundiales se disparan y, meses después, también el chocolate en España. Este modelo lee el clima de ambos países para estimar el riesgo antes de tener las cifras oficiales: las cosechas de 2025 que se muestran aquí aún no están en nuestros datos de FAOSTAT.",
    share: (pct) => `Alrededor del ${pct}% del cacao mundial`, gauge: (year) => `probabilidad de mala cosecha en ${year}`,
    bad: "«Mala» significa una producción más de un 10% inferior a la media de las cinco cosechas anteriores (FAOSTAT).",
    drivers: "Qué mueve la previsión", driversUnit: "Efecto estandarizado sobre las probabilidades",
    driversNote: "Cada barra es el efecto de un valor más alto de lo normal: el rojo aumenta la probabilidad de mala cosecha y el verde la reduce. Regresión logística con variables estandarizadas.",
    driverNames: { rain_prev: "Más lluvia, campaña anterior", rain_same: "Más lluvia en la campaña", temp_prev: "Más calor, campaña anterior",
      temp_same: "Más calor en la campaña", oni_late_prev: "El Niño fuerte, año previo", oni_early: "El Niño fuerte, inicio de año",
      prev_anomaly: "Última cosecha sobre su media" },
    howGood: "¿Cómo de bueno es?", aucUnseen: "AUC en cosechas pasadas que nunca vio", thisModel: "Este modelo",
    baselines: { climatology: "Tasa base (cada cuánto fallan las cosechas)", el_nino_rule: "Regla de El Niño", persistence: "Igual que el año pasado" },
    aucNote: "Un AUC de 0,5 es lanzar una moneda y 1,0 es perfecto. El modelo supera a la tasa base y a la regla de El Niño, pero todavía no a «igual que el año pasado»: a una mala cosecha suele seguirle otra. Lo contamos en lugar de esconderlo. Evaluado en 50 años-país anteriores (Costa de Marfil y Ghana, 2000–2024), 6 de ellos malos; la tasa base y la regla de El Niño obtienen por casualidad el mismo AUC.",
    link: "Qué hace un choque del precio del cacao en los lineales españoles",
  },
  copilot: {
    title: "Reformula un producto.",
    lead: "Elige un producto. El Copilot propone hasta tres recetas que mantienen lo que hace cada ingrediente (endulzar, ligar, aportar grasa…), mejoran el Nutri-Score y usan menos de la materia prima que está detrás de un choque de precios.",
    tryNutella: "Pruébalo con Nutella",
    goals: { both: "Más sano y menos expuesto", nutriscore: "Más sano", exposure: "Menos expuesto" },
    goal: "Objetivo",
    headlineHealthier: (n) => `${n}, más sano.`, headlineLess: (n, c) => `${n} con menos ${c}.`,
    headlineBoth: (n, c) => `${n}, más sano${c ? ` y con menos ${c}` : ""}.`, commodityFallback: "materia prima",
    headlineError: (n) => `Reformulando ${n}.`,
    today: "Receta actual", printed: (g) => `Nutri-Score impreso en el envase: ${g}`, unknown: "desconocido",
    noneValid: "Ninguna receta pasó todas las comprobaciones para este objetivo. Prueba otro objetivo u otro producto.",
    proposal: (i) => `Propuesta ${i}`, pointsBetter: (n) => `${n} puntos de Nutri-Score mejor`,
    pointsLess: (n, c) => `${n} puntos menos de ${c ?? ""}`,
    ingredient: "Ingrediente", todayCol: "Hoy", proposed: "Propuesta", none: "nada", removed: "eliminado",
    flavourNotChecked: "sabor aún no comprobado",
    checks: { functions_kept: "funciones mantenidas", plausible: "plausible", within_shift: "dentro del margen", known_ingredients: "ingredientes conocidos" },
    alsoRead: "Lee también esto antes de usar una propuesta",
  },
  chat: {
    title: "Pregunta por cualquier producto o choque de precios.",
    lead: "El asistente responde con nuestros modelos: búsqueda de productos, contenido de materias primas, escenarios de precios y alternativas. Enumera cada consulta que hace y avisa cuando una estimación de precio no es fiable. No predice precios mundiales.",
    start: "Empieza con una de estas o escribe la tuya:",
    examples: ["¿Cuánto subiría la Nutella si el cacao sube un 40%?", "¿Qué productos están más expuestos al precio del café?", "Dame una alternativa a la Nocilla con menos cacao"],
    thinking: "Consultando nuestros modelos…", placeholder: "Pregunta por un producto o un choque de precios, en cualquier idioma", label: "Tu pregunta", ask: "Preguntar",
    raw: "datos", stepLimit: ", detenido en el límite de pasos", noTools: "Ha respondido sin consultar nada.",
    failed: (tool, err) => `${tool} falló: ${err}`,
    searched: (q, n) => `Ha buscado «${q}»: ${n} productos`, opened: "Ha abierto", listed: "Ha listado las materias primas que seguimos",
    ranShock: "Ha simulado un choque de precios:", onShelf: (v) => ` → ${v} en el lineal`, exposureOnly: " (solo exposición)",
    alternatives: (c, n) => `Ha buscado alternativas con menos ${c}: ${n} encontradas`,
    flavour: (i) => `Ha buscado ingredientes con un sabor parecido a ${i}`,
    mostExposed: "Ha listado los productos con más", harvest: (c) => `Ha consultado el riesgo de cosecha del ${c}`,
    functions: (n) => `Ha consultado qué hace${n === 1 ? "" : "n"} ${n} ingrediente${n === 1 ? "" : "s"} en una receta`,
    reformulated: "Ha propuesto reformulaciones para",
    unreachable: (e) => `No se ha podido contactar con el asistente: ${e}`,
    error: (d) => `El asistente no ha podido responder: ${d}`, errorGeneric: "El asistente no ha podido responder. Inténtalo de nuevo en un momento.",
  },
};

const DICTIONARIES: Record<Locale, Dictionary> = { en, es };

export function dictionary(lang: Locale): Dictionary {
  return DICTIONARIES[lang];
}

/** Commodity names in each language, until the API sends translated names (#81). */
const COMMODITY_ES: Record<string, string> = {
  cocoa: "cacao", coffee: "café", sugar: "azúcar", wheat: "trigo", sunflower_oil: "aceite de girasol",
};

export function commodityName(lang: Locale, id: string, englishName: string): string {
  return lang === "es" ? (COMMODITY_ES[id] ?? englishName).replace(/^./, (c) => c.toUpperCase()) : englishName;
}

/** The page's language from its `[lang]` segment (the layout already 404s anything else). */
export function asLocale(value: string): Locale {
  return isLocale(value) ? value : DEFAULT_LOCALE;
}
