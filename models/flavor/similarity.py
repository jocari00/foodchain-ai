"""C8 flavor embeddings v0: ingredients that share flavor compounds taste alike (FlavorGraph / FlavorDB data).

Each of FlavorGraph's 417 compound-annotated ingredients becomes a TF-IDF vector over its ~1,600 flavor compounds:
compounds found in almost every food (water-like, common acids) weigh little, distinctive ones (cocoa pyrazines)
weigh a lot. Two ingredients are flavor-similar if their vectors point the same way (cosine similarity).

Coverage is the main limit, and it is reported, not hidden:
- Base foods are well covered (cocoa 294 compounds, coffee 270, wheat 112, butter 131).
- Refined ingredients have almost no flavor of their own and are not (or barely) covered: sugar (5 compounds),
  refined oils (sunflower, palm, rapeseed: missing), starches, syrups. They are labelled **flavor-neutral**
  instead of getting a noisy vector. For a reformulation (C9) that is useful: swapping one neutral oil or sweetener
  for another doesn't change the taste.
- Ingredients with fewer than MIN_COMPOUNDS compounds are flagged `low_signal`.

numpy only (no scikit-learn), so the API image can use it. Data: ${DATA_DIR}/clean/flavor_compounds.parquet
(data/flavorgraph.py) and clean/flavor_categories.parquet.
"""

import re
from dataclasses import dataclass, field

import numpy as np

MIN_COMPOUNDS = 10

# Words of refined ingredients that add sweetness, fat or texture but (almost) no flavor of their own.
NEUTRAL_WORDS = {"sugar", "sucrose", "glucose", "dextrose", "fructose", "maltodextrin", "syrup", "starch", "oil",
                 "fat", "shortening", "margarine", "salt", "water", "gelatin", "pectin", "agar", "sweetener",
                 "substitute", "dextrin", "inulin", "lecithin", "fibre", "fiber"}
# Flavor-bearing exceptions: these "oils" / "sugars" carry the taste of their source.
NOT_NEUTRAL = {"olive_oil", "sesame_oil", "peanut_oil", "mustard_oil", "orange_oil", "coconut_oil", "walnut_oil",
               "truffle_oil", "maple_syrup", "brown_sugar"}


def is_neutral(name: str) -> bool:
    """'sunflower_oil', 'sugar', 'corn_starch' → True; 'olive_oil', 'cocoa', 'honey' → False."""
    return name not in NOT_NEUTRAL and bool(NEUTRAL_WORDS & set(name.split("_")))


def normalize(text: str) -> str:
    """'en:Cocoa-Powder', 'cocoa powder' → 'cocoa_powder'."""
    text = re.sub(r"^[a-z]{2}:", "", str(text).strip().lower())
    return re.sub(r"[^a-z0-9]+", "_", text).strip("_")


@dataclass
class FlavorSpace:
    names: list[str]
    vectors: np.ndarray                       # (n_ingredients, n_compounds), L2-normalised TF-IDF
    n_compounds: dict[str, int]
    categories: dict[str, str] = field(default_factory=dict)

    def __post_init__(self):
        self.index = {n: i for i, n in enumerate(self.names)}

    def match(self, text: str) -> str | None:
        """Our ingredient (text or OFF id) → a FlavorGraph ingredient: exact, else its first known word
        ('wheat_flour' → 'wheat', 'cocoa_mass' → 'cocoa'). None if nothing matches."""
        name = normalize(text)
        if name in self.index:
            return name
        parts = name.split("_")
        for n in range(len(parts) - 1, 0, -1):  # longest known prefix first: 'dark_chocolate_chips' → 'dark_chocolate'
            if "_".join(parts[:n]) in self.index:
                return "_".join(parts[:n])
        for p in parts:  # then any known word: 'roasted_hazelnut' → 'hazelnut'
            if p in self.index:
                return p
        return None

    def similar(self, text: str, limit: int = 5) -> dict:
        """The most flavor-similar ingredients to `text`, or why there is no answer."""
        query = normalize(text)
        matched = self.match(text)
        if is_neutral(query) or (matched and is_neutral(matched) and matched == query):
            return {"query": query, "matched_to": matched, "neutral": True, "neighbors": [],
                    "note": "Refined ingredient with (almost) no flavor of its own: other neutral ingredients of the "
                            "same function (oil, sugar, starch) can replace it without changing the taste."}
        if matched is None:
            return {"query": query, "matched_to": None, "neutral": False, "neighbors": [],
                    "note": "Not in the flavor data (FlavorGraph covers 417 base ingredients)."}
        sims = self.vectors @ self.vectors[self.index[matched]]
        order = [i for i in np.argsort(-sims, kind="stable") if self.names[i] != matched][:limit]
        return {
            "query": query, "matched_to": matched, "neutral": False,
            "low_signal": self.n_compounds[matched] < MIN_COMPOUNDS,
            "neighbors": [{"ingredient": self.names[i], "similarity": round(float(sims[i]), 3),
                           "category": self.categories.get(self.names[i])} for i in order],
            "note": None if self.n_compounds[matched] >= MIN_COMPOUNDS else
            f"Only {self.n_compounds[matched]} known compounds for {matched}: treat as indicative.",
        }

    def rank_of(self, query: str, target: str) -> float:
        """Rank of `target` among all other ingredients by similarity to `query` (for evaluation)."""
        return tie_aware_rank(self.vectors @ self.vectors[self.index[query]], self.index[query], self.index[target])


def tie_aware_rank(sims: np.ndarray, query: int, target: int) -> float:
    """1-based rank of `target` (the query itself excluded). Candidates with exactly the same score as the target
    share the average rank of the tie, so an uninformative all-zero query is not lucky or unlucky by name order."""
    others = np.delete(sims, query)
    s = sims[target]
    higher = int((others > s + 1e-12).sum())
    tied = int((np.abs(others - s) <= 1e-12).sum())  # includes the target
    return higher + (tied + 1) / 2


def build(pairs: list[tuple[str, str]], categories: dict[str, str] | None = None) -> FlavorSpace:
    """FlavorSpace from (ingredient, compound) rows: TF-IDF weights, L2-normalised rows."""
    names = sorted({i for i, _ in pairs})
    compounds = sorted({c for _, c in pairs})
    ii = {n: k for k, n in enumerate(names)}
    cc = {c: k for k, c in enumerate(compounds)}
    m = np.zeros((len(names), len(compounds)))
    for i, c in pairs:
        m[ii[i], cc[c]] = 1.0
    idf = np.log((1 + len(names)) / (1 + m.sum(axis=0))) + 1  # smooth idf, as in scikit-learn
    m *= idf
    m /= np.linalg.norm(m, axis=1, keepdims=True)
    counts = dict(zip(names, (m > 0).sum(axis=1).tolist()))
    return FlavorSpace(names, m, counts, categories or {})


def load_from(compounds_path: str, categories_path: str | None, con) -> FlavorSpace:
    """FlavorSpace from the two Parquet files (local or S3, through an open DuckDB connection)."""
    pairs = con.sql(f"SELECT ingredient, compound FROM '{compounds_path}'").fetchall()
    categories = dict(con.sql(f"SELECT ingredient, category FROM '{categories_path}'").fetchall()) \
        if categories_path else {}
    return build(pairs, categories)
