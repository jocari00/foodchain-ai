# C8 flavor embeddings v0

Which ingredients taste alike, so a reformulation (C9) can swap one for another without changing the flavor much.

**Data:** [FlavorGraph](https://github.com/lamypark/FlavorGraph) (Park et al., 2021, Apache-2.0), pinned commit
`8d3472d`: which flavor compounds (from FlavorDB) each ingredient contains. `python data/flavorgraph.py` →
`clean/flavor_compounds.parquet` (417 ingredients, 1,633 compounds, 35,824 links) and `clean/flavor_categories.parquet`.
FooDB was the plan's other source but sits behind a Cloudflare check, so scripts can't download it.

**Method (`similarity.py`, numpy only):** one TF-IDF vector per ingredient over its compounds (distinctive compounds
weigh more than ones found everywhere); similarity = cosine. Our ingredients (OFF text or ids like `en:cocoa-powder`)
are matched to FlavorGraph names exactly, else by their first known word (`wheat flour` → `wheat`).

**Coverage, stated plainly:** only 417 of FlavorGraph's 6,653 ingredients have compounds (the rest only have recipe
co-occurrence, which measures what goes *together*, not what can *replace* what, so it is not used). Base foods are
well covered (cocoa 294 compounds, coffee 270, wheat 112, butter 131). Refined sugars, oils and starches are not, and
have little flavor of their own: they are labelled **flavor-neutral** (`neutral: true`) instead of getting a noisy
vector. Two of our five commodities are refined (sugar, sunflower oil). Ingredients with < 10 compounds are flagged
`low_signal`.

**Evaluation (`evaluate.py`, model-eval skill):** 32 known culinary substitute pairs (`substitute_pairs.csv`, written
before looking at any output, both ways = 64 queries), each ranked among the other 416 ingredients (tied scores share
their average rank). Headline: hit@5; secondary: MRR. Baselines: random, same food category first, similar names
(character 3-gram TF-IDF). Results in `docs/RESULTS.md`; MLflow experiment `flavor`. No tuning on these pairs: they
are the only test set.

**Where it is used:** `GET /ingredients/{name}/similar-flavor` (`api/flavor.py`) and the agent tool `similar_flavor`.

**v1 ideas (not done):** LLM-written flavor descriptors for refined / uncovered ingredients (needs an LLM key);
correct the pull of ingredients with very many compounds (chestnut, pistachio appear in many top-5 lists); a second,
independent set of substitute pairs to tune on.

```bash
python data/flavorgraph.py             # download (5.5 MB) + clean tables
python models/flavor/evaluate.py       # metrics, MLflow, RESULTS.md row
python -m pytest -q models/flavor      # tests on a hand-built fixture (no download)
```
