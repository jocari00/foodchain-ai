"""A recipe and everything the optimizer needs to judge it (C9 reformulation optimizer).

A recipe is {token: share} with shares summing to 1 (token = OFF ingredient id, else the normalized text).
`Context` holds the lookups, all precomputed so that nothing here needs torch (the API Lambda runs this):
- profiles:    nutrient profiles per token (models/optimizer/nutrients.py), to estimate the nutrition of ANY recipe;
- functions:   what each token does in a recipe (C6, models/functions);
- commodity:   which commodity a token belongs to (data/commodity_rules.py), to compute exposure;
- pmi:         how plausible two ingredients are together (co-occurrence in OFF products), a Lambda-safe stand-in for
               the Ingredient BERT (C7) score: the BERT needs torch, so v0 does not use it;
- substitutes: swaps the search may try (models/optimizer/substitutions.yaml, restricted to tokens that have a profile).
Both the original and the candidates are judged with the SAME estimated nutrition, so "points gained" is a difference
inside one model, not a comparison with the product's real label.
"""

from dataclasses import dataclass, field
from itertools import combinations

from models.optimizer import nutriscore

IGNORED_FUNCTIONS = {"other", "not_an_ingredient"}  # not a role a reformulation has to keep
UNSEEN_PMI = -1.0  # two known ingredients never seen together: mildly implausible, not impossible
MIN_SHARE = 0.005  # below 0.5% an ingredient is dropped from a candidate


@dataclass
class Context:
    tokens: list[str]
    profiles: dict  # nutrient -> sequence of profile values aligned with `tokens`
    functions: dict[str, set[str]] = field(default_factory=dict)
    commodity: dict[str, str | None] = field(default_factory=dict)
    pmi: dict[tuple[str, str], float] = field(default_factory=dict)
    substitutes: dict[str, list[str]] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)  # a readable name per token (for the API's answers)

    def __post_init__(self):
        self.index = {t: i for i, t in enumerate(self.tokens)}

    def known(self, token: str) -> bool:
        return token in self.index


def normalize(recipe: dict[str, float]) -> dict[str, float]:
    kept = {t: s for t, s in recipe.items() if s >= MIN_SHARE}
    total = sum(kept.values())
    return {t: s / total for t, s in kept.items()} if total else {}


def nutrients(recipe: dict[str, float], ctx: Context) -> dict[str, float]:
    """Estimated nutrients per 100 g. Tokens without a profile contribute nothing (counted in `unknown_share`)."""
    out = {}
    for nutrient, profile in ctx.profiles.items():
        out[nutrient] = float(sum(share * profile[ctx.index[t]] for t, share in recipe.items() if ctx.known(t)))
    return out


def unknown_share(recipe: dict[str, float], ctx: Context) -> float:
    return sum(share for t, share in recipe.items() if not ctx.known(t))


def nutri_points(recipe: dict[str, float], ctx: Context) -> int | None:
    return nutriscore.from_nutrients(nutrients(recipe, ctx))


def exposure(recipe: dict[str, float], ctx: Context, commodity: str) -> float:
    """Share of the recipe (percentage points) made of ingredients linked to `commodity`."""
    return 100 * sum(share for t, share in recipe.items() if ctx.commodity.get(t) == commodity)


def functions_of(recipe: dict[str, float], ctx: Context) -> set[str]:
    return {f for t in recipe for f in ctx.functions.get(t, set())} - IGNORED_FUNCTIONS


def plausibility(recipe: dict[str, float], ctx: Context) -> float:
    """Mean PMI (bits) over the pairs of known ingredients in the recipe; 0 when there are fewer than two."""
    tokens = sorted(t for t in recipe if ctx.known(t))
    pairs = list(combinations(tokens, 2))
    if not pairs:
        return 0.0
    return sum(ctx.pmi.get(p, UNSEEN_PMI) for p in pairs) / len(pairs)


def check(recipe: dict[str, float], original: dict[str, float], ctx: Context, max_shift: float,
          plausibility_margin: float = 0.5) -> dict[str, bool]:
    """The hard constraints of a candidate; a recipe is valid when every value is True."""
    shift = {t: abs(recipe.get(t, 0.0) - original.get(t, 0.0)) for t in set(recipe) | set(original)}
    swapped_in = [t for t in recipe if t not in original]
    return {
        "functions_kept": functions_of(original, ctx) <= functions_of(recipe, ctx),
        "plausible": plausibility(recipe, ctx) >= plausibility(original, ctx) - plausibility_margin,
        # an original ingredient moves by at most max_shift; a new one (a swap) takes at most twice that
        "within_shift": all(v <= max_shift + 1e-9 for t, v in shift.items() if t in original) and
                        all(recipe[t] <= 2 * max_shift + 1e-9 for t in swapped_in),
        "known_ingredients": all(ctx.known(t) for t in swapped_in),
    }
