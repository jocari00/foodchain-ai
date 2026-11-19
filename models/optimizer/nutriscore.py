"""Nutri-Score, 2023 algorithm for GENERAL FOODS, from nutrients per 100 g (C9 reformulation optimizer).

Points = N (negative: energy, sugars, saturated fat, salt) - P (positive: protein, fibre, fruit/veg/legumes/nuts).
Protein points are not counted when N >= 11 and fruit/veg/legumes/nuts < 80%. Grade: A <= 0, B 1-2, C 3-10, D 11-18, E >= 19.

Written from the public specification as I know it, NOT copied from a reference implementation: check it against OFF's
own `nutriscore_grade` on real products (models/optimizer/evaluate.py reports the agreement). v0 does not cover the
beverage and fats/oils/nuts variants of the algorithm: for those products the score is only indicative.
"""

KCAL_TO_KJ = 4.184

# Each tuple: the value must be STRICTLY greater than the threshold to earn that point (so 335 kJ -> 0, 335.1 -> 1).
ENERGY_KJ = (335, 670, 1005, 1340, 1675, 2010, 2345, 2680, 3015, 3350)
SUGARS_G = (3.4, 6.8, 10, 14, 17, 20, 24, 27, 31, 34, 37, 41, 44, 48, 51)
SATURATED_FAT_G = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
SALT_G = tuple(round(0.2 * k, 1) for k in range(1, 21))  # 0.2 ... 4.0
PROTEIN_G = (2.4, 4.8, 7.2, 9.6, 12, 14, 17)
FIBRE_G = (3.0, 4.1, 5.2, 6.3, 7.4)
FRUIT_VEG_PCT = ((40, 1), (60, 2), (80, 5))  # (threshold, points): > 80 earns 5

GRADE_LIMITS = (("A", 0), ("B", 2), ("C", 10), ("D", 18))  # score <= limit; above the last one: E


def points(value: float, thresholds: tuple) -> int:
    """How many thresholds the value strictly exceeds."""
    return sum(value > t for t in thresholds)


def fruit_veg_points(pct: float) -> int:
    return max((p for t, p in FRUIT_VEG_PCT if pct > t), default=0)


def score(energy_kj: float, sugars: float, saturated_fat: float, salt: float, protein: float, fibre: float,
          fruit_veg_pct: float = 0.0) -> int:
    negative = (points(energy_kj, ENERGY_KJ) + points(sugars, SUGARS_G)
                + points(saturated_fat, SATURATED_FAT_G) + points(salt, SALT_G))
    fruit_veg = fruit_veg_points(fruit_veg_pct)
    protein_points = 0 if negative >= 11 and fruit_veg_pct < 80 else points(protein, PROTEIN_G)
    return negative - (protein_points + points(fibre, FIBRE_G) + fruit_veg)


def grade(points_: int) -> str:
    return next((g for g, limit in GRADE_LIMITS if points_ <= limit), "E")


def from_nutrients(nutrients: dict) -> int | None:
    """Score from a dict of OFF-style nutrients per 100 g (energy-kcal, sugars, saturated-fat, salt, proteins, fiber,
    fruits-vegetables-nuts-estimate-from-ingredients). None when a required nutrient is missing."""
    required = ("energy-kcal", "sugars", "saturated-fat", "salt", "proteins", "fiber")
    if any(nutrients.get(k) is None for k in required):
        return None
    return score(nutrients["energy-kcal"] * KCAL_TO_KJ, nutrients["sugars"], nutrients["saturated-fat"],
                 nutrients["salt"], nutrients["proteins"], nutrients["fiber"],
                 nutrients.get("fruits-vegetables-nuts-estimate-from-ingredients") or 0.0)
