"""Commodity exposure per product: what % of each product comes from cocoa, sugar, wheat, ...

Input:  ${DATA_DIR}/clean/ingredients.parquet   (data/ingredients.py)
        ${DATA_DIR}/clean/off_spain.parquet     (names/categories, for the report only)
Output: ${DATA_DIR}/features/exposure.parquet               one row per (product, commodity) with exposure > 0
        ${DATA_DIR}/features/ingredient_commodity.parquet   the ingredient → commodity links used
        "Exposure" section of docs/DATA_REPORT.md

Linking uses the keyword baseline in data/commodity_rules.py (the linker C1 will replace it).

Exposure (commodity-mapping skill), without double counting:
- Each ingredient row's `percent_estimate` is a share of the whole product (OFF), at every depth.
- Sum the linked **leaf** rows (no sub-ingredients).
- A parent linked to a commodity with **no** descendant linked to that commodity counts itself
  ("chocolate" listed without sub-ingredients = cocoa). If its children are listed, they count instead.
- Divide by the product's total leaf estimate, so exposure is in [0, 100] even when OFF's estimates
  don't sum to exactly 100.

Run from the repo root: python data/exposure.py
"""

import re

import pandas as pd

import storage
from commodity_rules import commodity_ids, link
from ingredient_quality import is_blob, is_junk, is_qualifier, strip_leading_heading
from report_utils import write_section

INGREDIENTS = storage.path("clean", "ingredients.parquet")
PRODUCTS = storage.path("clean", "off_spain.parquet")
OUT = storage.path("features", "exposure.parquet")
OUT_LINKS = storage.path("features", "ingredient_commodity.parquet")

MAX_DEPTH = 6  # OFF nesting is at most 4-5 levels deep

# --- Junk filter (QA-33, QA-3): rules in data/ingredient_quality.py, shared with the product page ---------------
MAX_BLOB_SHARE = 0.30   # unsplit paragraphs above this share: composition unknown, no exposure at all
# A product can be 100% one commodity only if a category says it's that commodity in pure form (QA2-1): spaghetti is
# 100% durum wheat, a sugar bag 100% sugar; a candy, a jam or a bonbon at 100% has an incomplete ingredient list.
PURE_CATEGORY = {
    "wheat": r"pasta|spaghetti|macaroni|noodle|flour|semolina|semola|couscous|bulgur|wheat|bran|seitan",
    "sugar": r"(?:^|[:-])sugars?$|cane-sugar|beet-sugar|azucar|sucre",
    "coffee": r"coffee|cafe",
    "cocoa": r"cocoa-powder|cocoa-bean|cocoa-nib|cocoa-mass|cocoa-paste|cocoa-butter|cacao",
    "sunflower_oil": r"sunflower|girasol",
}
# ...or the product's own name says so ("Azúcar blanco", "Café en grano", "Chocolate 99% cacao", "3 min Fusilli"),
# for the many products whose category is missing.
PURE_NAME = {
    "wheat": r"pasta|spaghett|espaguet|macarr|fideo|fusilli|penne|tallar|tagliat|vermicel|lasa[gñ]|farfall|rigatoni|noodle|harina|flour|"
             r"s[eé]mola|semoule|cous ?cous|bulgur|trigo|wheat|salvado",
    "sugar": r"^\s*az[uú]car|\bsugar\b|^\s*sucre|panela",
    "coffee": r"caf[eé]|coffee|espresso|ristretto|lungo|ar[aá]bica|robusta|c[aá]psula",
    "cocoa": r"(?:cacao|cocoa|cacau).*(?:99|100) ?%|(?:99|100) ?%.*(?:cacao|cocoa|cacau)|cacao (?:puro|en polvo|desgrasado)|"
             r"cocoa powder|puro 100|nibs|chocolate.*100 ?%|100 ?%.*chocolate",
    "sunflower_oil": r"aceite.*girasol|sunflower oil|huile de tournesol",
}
FULL = 99.9
MAX_ROWS = 150          # more parsed rows than this = the whole pack text in many languages (QA2-19): unknown
MAX_JUNK_SHARE = 0.40   # junk took this much of OFF's estimates: the rest are distorted too, hide (QA2-19)
NEGATION = r"\b(?:zero|sin|sans|free|senza|ohne)\b|\b0 ?%"   # "Cola ZERO AZÚCARES" is not 100% sugar


def implausible_full(exposure: pd.DataFrame, categories: pd.DataFrame) -> pd.Series:
    """True for exposure rows at ~100% whose product neither has a category nor a name saying it is that commodity
    in pure form. categories: code, categories_tags (list), name."""
    full = exposure["exposure_pct"] >= FULL
    if not full.any():
        return full
    tags = categories.set_index("code")["categories_tags"]
    names = categories.set_index("code")["name"] if "name" in categories else pd.Series(dtype=str)
    def ok(row):
        cats = tags.get(row.code)
        cats = [] if cats is None or isinstance(cats, float) or cats is pd.NA else [c for c in cats if isinstance(c, str)]
        name = names.get(row.code)
        name = name.lower() if isinstance(name, str) else ""
        return (any(re.search(PURE_CATEGORY.get(row.commodity, "$^"), c.lower()) for c in cats)
                or bool(re.search(PURE_NAME.get(row.commodity, "$^"), name)))
    pure = exposure[full].apply(ok, axis=1)
    return full & ~pure.reindex(exposure.index, fill_value=True)


def junk_or_blob(text: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(junk, blob) flags per ingredient row (rules in data/ingredient_quality.py)."""
    t = text.fillna("")
    return t.map(is_junk).astype(bool), t.map(is_blob).astype(bool)


def usable_rows(rows: pd.DataFrame) -> pd.DataFrame:
    """Drop junk rows, and whole products whose share can't be trusted.

    rows needs: code, idx, has_children, text_norm, percent_estimate, is_in_taxonomy, ingredient_id (and the columns
    compute_exposure uses). Rules:
    - junk rows (headings, nutrition-table text, storage/lot/allergen lines, 1–2 letter fragments) never count; a junk
      heading with sub-ingredients just stops counting itself, its children still do;
    - junk is known not to be food, so the shares are recomputed over the real ingredients; but when junk took more
      than 40% of OFF's estimates, the remaining estimates are distorted too (they were computed with the junk in the
      list), so the product gets no exposure rather than a false one (QA2-19: a 72% dark chocolate read as 28% cocoa);
    - unsplit paragraphs ("blobs", > 8 words) are unknown content: a product where blobs exceed 30% of the leaf
      estimates gets no exposure (its real composition is unknown); below that they are dropped too;
    - a product left with one ingredient keeps 100% (a sugar or coffee pack), except when that ingredient is
      chocolate, itself a mix ("chocolates" alone, KitKat), or the text negates it ("Cola ZERO AZÚCARES").
    """
    rows = rows.copy()
    # "INGREDIENTES Harina de trigo": keep the ingredient, re-link it (QA2-20)
    stripped = rows["text_norm"].map(strip_leading_heading)
    changed = stripped.ne(rows["text_norm"]) & stripped.notna()
    if changed.any():
        rows.loc[changed, "text_norm"] = stripped[changed]
        rows.loc[changed, "commodity"] = [link(t, i) for t, i in zip(rows.loc[changed, "text_norm"], rows.loc[changed, "ingredient_id"])]
    # "harina de trigo" + "integral 30%": the qualifier's share goes back to the ingredient before it (QA2-20)
    qual = rows["text_norm"].map(is_qualifier) & ~rows["has_children"]
    if qual.any():
        rows = rows.sort_values(["code", "idx"]).reset_index(drop=True)
        qual = rows["text_norm"].map(is_qualifier) & ~rows["has_children"]
        prev = rows.groupby("code")["idx"].shift(1)
        for i in rows.index[qual]:
            j = i - 1
            if j >= 0 and rows.at[j, "code"] == rows.at[i, "code"] and not rows.at[j, "has_children"]:
                rows.at[j, "percent_estimate"] = (rows.at[j, "percent_estimate"] or 0) + (rows.at[i, "percent_estimate"] or 0)
        rows = rows[~qual]
    rows["junk"], rows["blob"] = junk_or_blob(rows["text_norm"])
    leaves = rows[~rows["has_children"]].copy()
    leaves["pe"] = leaves["percent_estimate"].fillna(0.0).clip(lower=0)
    total = leaves.groupby("code")["pe"].sum()
    bad = leaves[leaves["blob"]].groupby("code")["pe"].sum()   # junk is known non-ingredients: just removed
    junk_pe = leaves[leaves["junk"]].groupby("code")["pe"].sum()
    junk_share = (junk_pe / total.where(total > 0)).reindex(total.index).fillna(0)
    bad_share = (bad / total.where(total > 0)).reindex(total.index).fillna(0)
    drop = set(bad_share[bad_share > MAX_BLOB_SHARE].index)
    drop |= set(junk_share[junk_share > MAX_JUNK_SHARE].index)
    n_rows = rows.groupby("code").size()
    drop |= set(n_rows[n_rows > MAX_ROWS].index)

    kept = rows[~rows["junk"] & ~rows["blob"] & ~rows["code"].isin(drop)]
    kept_leaves = kept[~kept["has_children"]]
    n_leaves = kept_leaves.groupby("code").size()
    single = kept_leaves[kept_leaves["code"].isin(n_leaves[n_leaves == 1].index)]
    text = single["text_norm"].fillna("").str.lower() + " " + single["ingredient_id"].fillna("").str.lower()
    raw = ~text.str.contains("chocolat") & ~text.str.contains(NEGATION)
    drop |= set(single.loc[~raw, "code"])
    return kept[~kept["code"].isin(drop)].drop(columns=["junk", "blob"])


def link_rows(rows: pd.DataFrame) -> pd.Series:
    """Commodity per row, computed once per distinct (text, id) pair."""
    pairs = rows[["text_norm", "ingredient_id"]].drop_duplicates()
    pairs["commodity"] = [link(t, i) for t, i in zip(pairs["text_norm"], pairs["ingredient_id"])]
    return rows.merge(pairs, on=["text_norm", "ingredient_id"], how="left")["commodity"]


def compute_exposure(rows: pd.DataFrame) -> pd.DataFrame:
    """rows: one per ingredient (code, idx, parent_idx, has_children, percent_estimate, is_declared, commodity).

    Returns one row per (code, commodity) with exposure_pct > 0 and declared_share.
    """
    rows = rows.copy()
    rows["percent_estimate"] = rows["percent_estimate"].fillna(0.0).clip(lower=0)

    # Which commodities appear among each row's descendants? Walk every linked row up through its ancestors.
    parent_of = rows[["code", "idx", "parent_idx"]].rename(columns={"idx": "ancestor", "parent_idx": "next"})
    level = rows.loc[rows["commodity"].notna() & rows["parent_idx"].notna(), ["code", "parent_idx", "commodity"]]
    level = level.rename(columns={"parent_idx": "ancestor"}).astype({"ancestor": "int64"})
    found = []
    for _ in range(MAX_DEPTH):
        if level.empty:
            break
        found.append(level)
        level = level.merge(parent_of, on=["code", "ancestor"])[["code", "next", "commodity"]]
        level = level.dropna(subset=["next"]).rename(columns={"next": "ancestor"}).astype({"ancestor": "int64"})
    desc = (
        pd.concat(found).drop_duplicates().rename(columns={"ancestor": "idx"}).assign(has_desc_same=True)
        if found else pd.DataFrame({"code": [], "idx": [], "commodity": [], "has_desc_same": []})
    )

    rows = rows.merge(desc.astype({"idx": "int64"}), on=["code", "idx", "commodity"], how="left")
    rows["has_desc_same"] = rows["has_desc_same"].fillna(False).astype(bool)
    counts = rows["commodity"].notna() & (~rows["has_children"] | ~rows["has_desc_same"])

    leaf_total = rows.loc[~rows["has_children"]].groupby("code")["percent_estimate"].sum().rename("leaf_total")
    contrib = rows.loc[counts].assign(
        declared_part=lambda d: d["percent_estimate"].where(d["is_declared"], 0.0)
    )
    out = contrib.groupby(["code", "commodity"]).agg(
        share=("percent_estimate", "sum"),
        declared=("declared_part", "sum"),
        n_ingredients=("percent_estimate", "size"),
    ).reset_index()
    out = out.merge(leaf_total, on="code")
    out = out[(out["leaf_total"] > 0) & (out["share"] > 0)]
    out["exposure_pct"] = (100 * out["share"] / out["leaf_total"]).clip(upper=100).round(3)
    out["declared_share"] = (out["declared"] / out["share"]).clip(upper=1).round(3)
    out = out[out["exposure_pct"] >= 0.05]  # drop shares that would show as "0.0%" (QA2-22: "+0.0%, 0% coffee")
    return out[["code", "commodity", "exposure_pct", "declared_share", "n_ingredients"]].sort_values(
        ["commodity", "exposure_pct"], ascending=[True, False], ignore_index=True
    )


def main():
    con = storage.connect()
    rows = con.sql(f"""
        SELECT code, idx, parent_idx, has_children, text_norm, ingredient_id, percent_estimate, is_declared,
               is_in_taxonomy
        FROM '{INGREDIENTS}'
    """).df()
    rows["commodity"] = link_rows(rows)

    n_all = rows["code"].nunique()
    rows = usable_rows(rows)
    print(f"Junk filter: {n_all - rows['code'].nunique():,} of {n_all:,} products left without a usable ingredient list")
    exposure = compute_exposure(rows)
    categories = con.sql(f"""SELECT code, categories_tags, coalesce(list_filter(product_name, x -> x.lang = 'es')[1].text,
        list_filter(product_name, x -> x.lang = 'main')[1].text, product_name[1].text) AS name FROM '{PRODUCTS}'""").df()
    bad_full = implausible_full(exposure, categories)
    print(f"Implausible 100%: {int(bad_full.sum()):,} product rows dropped (incomplete lists in mixed categories)")
    exposure = exposure[~bad_full].reset_index(drop=True)
    storage.write_parquet(exposure, OUT, con)

    links = (
        rows.groupby(["text_norm", "ingredient_id", "commodity"], dropna=False).size().rename("n_rows").reset_index()
    )
    storage.write_parquet(links, OUT_LINKS, con)

    # --- Report -----------------------------------------------------------------------
    con.register("exposure", exposure)
    n_products, n_usable = n_all, rows["code"].nunique()
    summary = con.sql("""
        SELECT commodity, count(*) AS n, median(exposure_pct) AS med, quantile_cont(exposure_pct, 0.9) AS p90,
               count(*) FILTER (exposure_pct >= 10) AS n10, avg(declared_share) AS decl
        FROM exposure GROUP BY commodity
    """).df().set_index("commodity")

    # Plausibility: median cocoa exposure in categories with known typical cocoa content.
    checks = con.sql(f"""
        SELECT label, count(*) AS n, median(e.exposure_pct) AS med
        FROM (VALUES ('en:dark-chocolates', 'Dark chocolate bars'), ('en:milk-chocolates', 'Milk chocolate bars'),
                     ('en:cocoa-and-hazelnuts-spreads', 'Cocoa-hazelnut spreads'),
                     ('en:chocolate-biscuits', 'Chocolate biscuits')) c(tag, label)
        JOIN '{PRODUCTS}' p ON list_contains(p.categories_tags, c.tag)
        JOIN exposure e ON e.code = p.code AND e.commodity = 'cocoa'
        GROUP BY label ORDER BY med DESC
    """).fetchall()

    lines = [
        "## Exposure (keyword-baseline linker)",
        "",
        "Generated by `data/exposure.py` → `${DATA_DIR}/features/exposure.parquet`. Links from",
        "`data/commodity_rules.py` (rules in `commodities.yaml`); exposure = linked leaf `percent_estimate`",
        "/ product leaf total, without double counting (method in the script docstring).",
        "",
        f"Products with an ingredient list: {n_products:,}, of which {n_usable:,} have a usable one (the rest are "
        "headings, nutrition-table OCR or unsplit paragraphs: `data/ingredient_quality.py`). Ingredient rows linked to a commodity: "
        f"{int(rows['commodity'].notna().sum()):,} of {len(rows):,}.",
        "",
        "| Commodity | Exposed products | ≥10% exposure | Median exposure | 90th pct | Share of exposure with a declared % |",
        "|---|---|---|---|---|---|",
    ]
    for c in commodity_ids():
        if c in summary.index:
            r = summary.loc[c]
            lines.append(
                f"| {c} | {int(r.n):,} | {int(r.n10):,} | {r.med:.1f}% | {r.p90:.1f}% | {r.decl:.0%} |"
            )
    lines += [
        "",
        "Plausibility check: median cocoa exposure by category",
        "",
        "| Category | Products | Median cocoa exposure |",
        "|---|---|---|",
        *[f"| {label} | {n:,} | {med:.1f}% |" for label, n, med in checks],
        "",
        "Notes:",
        "",
        "- \"Declared %\" = share of the exposure coming from ingredients whose own % is printed on the label;",
        "  the rest relies on Open Food Facts estimates.",
        "- Chocolate listed without its sub-ingredients counts entirely as cocoa (an upper bound).",
        "- This is the **keyword baseline**; C1 (the trained linker) must beat it on the hand-labelled test set (#6).",
        "",
    ]
    write_section("exposure", "\n".join(lines))
    print("\n".join(lines))
    print(f"Wrote {OUT} ({len(exposure):,} rows) and {OUT_LINKS}")


if __name__ == "__main__":
    main()
