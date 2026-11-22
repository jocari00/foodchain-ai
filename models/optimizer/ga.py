"""Genetic algorithm and random-search baseline for the reformulation optimizer (C9). Plain Python, fixed seed.

An individual is a recipe ({token: share}). Moves:
- shift: move a few percentage points from one ingredient to another;
- swap: replace an ingredient (all of it, or half) by one of its substitutes (ctx.substitutes).
Crossover blends two recipes. Every candidate is repaired (shares clipped to +-max_shift of the original, tiny
ingredients dropped, renormalized) and judged by `evaluate`: hard constraints (models/optimizer/recipe.py `check`)
and the goal. The random search draws candidates with the same moves and the same number of evaluations, and keeps the
best valid one, so the comparison isolates what the GA's selection adds.
"""

import random
import re
from dataclasses import dataclass, field

from models.optimizer import recipe as R

GOALS = ("nutriscore", "exposure", "both")


@dataclass
class Problem:
    original: dict[str, float]
    ctx: R.Context
    goal: str = "both"
    commodity: str | None = None  # the commodity whose exposure to cut (goals "exposure" / "both")
    max_shift: float = 0.10  # an ingredient may move by at most 10 percentage points
    seed: int = 8
    keep: dict[str, float] = field(default_factory=dict)  # token -> least share it must keep (what the product is named after)

    def __post_init__(self):
        if self.goal not in GOALS:
            raise ValueError(f"goal must be one of {GOALS}")
        self.base_points = R.nutri_points(self.original, self.ctx)
        self.base_exposure = R.exposure(self.original, self.ctx, self.commodity) if self.commodity else 0.0


def evaluate(recipe: dict[str, float], p: Problem) -> dict:
    """Constraints, objectives and a scalar fitness (higher is better) for one candidate."""
    checks = R.check(recipe, p.original, p.ctx, p.max_shift)
    points = R.nutri_points(recipe, p.ctx)
    expo = R.exposure(recipe, p.ctx, p.commodity) if p.commodity else 0.0
    kept = all(recipe.get(t, 0.0) >= floor for t, floor in p.keep.items())
    valid = all(checks.values()) and points is not None and kept
    gained = (p.base_points - points) if points is not None and p.base_points is not None else 0
    cut = p.base_exposure - expo
    if p.goal == "nutriscore":
        goal_value = gained
    elif p.goal == "exposure":
        goal_value = cut / 10  # 10 points of exposure ~ 1 Nutri-Score point
    else:
        goal_value = gained + cut / 10
    return {"valid": valid, "checks": checks, "points": points, "points_gained": gained, "exposure": expo,
            "exposure_cut": cut, "improved": valid and (gained >= 1 or cut >= 1.0),
            "fitness": goal_value if valid else -1000 - sum(not v for v in checks.values()) - (not kept)}


ADDITIVE = re.compile(r"^en:e(?!42[01]\b|953\b|96[5-8]\b)\d|flavouring|aroma|emulsifier|stabiliser|thickener|gelling|humectant|raising-agent|"
                      r"colour|preservative|antioxidant|acidity-regulator|^en:acid$")  # E-numbers (not bulk polyols E420, E421, E953, E965–E968), flavourings, additive classes
ADDITIVE_MAX_RISE = 0.01  # they may rise by at most 1 point (QA4: Coca-Cola got 6.5% phosphoric acid in place of sugar)


def repair(recipe: dict[str, float], p: Problem) -> dict[str, float]:
    clipped = {}
    for token, share in recipe.items():
        if token in p.original:
            share = min(max(share, p.original[token] - p.max_shift), p.original[token] + p.max_shift)
        if ADDITIVE.search(token):
            share = min(share, p.original.get(token, 0.0) + ADDITIVE_MAX_RISE)
        clipped[token] = max(share, 0.0)
    return R.normalize(clipped)


def shift_move(recipe: dict[str, float], p: Problem, rng: random.Random) -> dict[str, float]:
    tokens = sorted(recipe)
    if len(tokens) < 2:
        return dict(recipe)
    src, dst = rng.sample(tokens, 2)
    commodity = p.ctx.commodity.get(src)
    if commodity and commodity == p.ctx.commodity.get(dst):
        return dict(recipe)  # two forms of one commodity (sunflower oil and high-oleic sunflower oil): not a change (QA2-18)
    amount = min(recipe[src], rng.uniform(0.01, p.max_shift))
    out = dict(recipe)
    out[src] -= amount
    out[dst] += amount
    return out


def swap_move(recipe: dict[str, float], p: Problem, rng: random.Random) -> dict[str, float]:
    options = [(t, s) for t in sorted(recipe) for s in p.ctx.substitutes.get(t, []) if s not in recipe and p.ctx.known(s)]
    if not options:
        return shift_move(recipe, p, rng)
    token, substitute = rng.choice(options)
    moved = min(recipe[token] * rng.choice([0.5, 1.0]), p.max_shift)
    out = dict(recipe)
    out[token] -= moved
    out[substitute] = moved
    return out


def mutate(recipe: dict[str, float], p: Problem, rng: random.Random) -> dict[str, float]:
    move = swap_move if rng.random() < 0.4 else shift_move
    return repair(move(recipe, p, rng), p)


def crossover(a: dict[str, float], b: dict[str, float], p: Problem, rng: random.Random) -> dict[str, float]:
    w = rng.random()
    return repair({t: w * a.get(t, 0.0) + (1 - w) * b.get(t, 0.0) for t in sorted(set(a) | set(b))}, p)  # sorted: same result in every process (QA4)


def best_of(scored: list[tuple[float, dict]], k: int) -> list[dict]:
    """The k best distinct recipes (by rounded shares), best first."""
    seen, out = set(), []
    for _, recipe in sorted(scored, key=lambda x: -x[0]):
        key = tuple(sorted((t, round(s, 3)) for t, s in recipe.items()))
        if key not in seen:
            seen.add(key)
            out.append(recipe)
        if len(out) == k:
            break
    return out


def optimize(p: Problem, budget: int = 3000, population: int = 40, top_k: int = 3) -> list[dict]:
    """GA with about `budget` evaluations. Returns the top_k valid recipes found (possibly fewer, or none)."""
    rng = random.Random(p.seed)
    pop = [p.original] + [mutate(p.original, p, rng) for _ in range(population - 1)]
    scored, evaluations = [], 0
    while evaluations < budget:
        results = [(evaluate(r, p), r) for r in pop]
        evaluations += len(pop)
        scored += [(e["fitness"], r) for e, r in results]
        ranked = sorted(results, key=lambda x: -x[0]["fitness"])
        elite = [r for _, r in ranked[: max(2, population // 5)]]
        children = []
        while len(children) < population - len(elite):
            if rng.random() < 0.5:
                a, b = rng.sample(ranked[: population // 2], 2)
                children.append(mutate(crossover(a[1], b[1], p, rng), p, rng))
            else:
                children.append(mutate(rng.choice(elite), p, rng))
        pop = elite + children
    return [r for r in best_of(scored, top_k * 3) if evaluate(r, p)["valid"] and r != p.original][:top_k]


def random_search(p: Problem, budget: int = 3000, top_k: int = 3) -> list[dict]:
    """Same moves, same budget, no selection: each candidate is the original after 1-4 random moves."""
    rng = random.Random(p.seed)
    scored = []
    for _ in range(budget):
        candidate = p.original
        for _ in range(rng.randint(1, 4)):
            candidate = mutate(candidate, p, rng)
        scored.append((evaluate(candidate, p)["fitness"], candidate))
    return [r for r in best_of(scored, top_k * 3) if evaluate(r, p)["valid"] and r != p.original][:top_k]
