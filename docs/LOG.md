# Log — what we believe, and why we chose it

One entry per belief tested or decision taken, oldest first. Add yours at the bottom: date, what you believed
or found, what you decided, why. Evidence lives in `docs/DATA_REPORT.md`, `docs/RESULTS.md` and the linked PRs.

---

### 30 Sep — Session 1: five ideas, two selected
- **Ideas:** label photo → structured data; canteen menu footprint; Eco-Score gap filler; lower-impact swap finder;
  FoodChain AI (commodity-shock radar).
- **Decision:** FoodChain AI (strongest uniqueness and a clear business question) + Eco-Score gap filler (cleanest
  ground truth). They share the product table and the ingredient parser.
- **Why not the others:** label photo needs OCR nobody has done; canteen menu has no dataset or ground truth; swap
  finder folded into FoodChain AI's substitutes.

### 30 Sep — Challenges from Groups 8 and 5 → our commitments
- **"Where does the AI add value over share × price × factor?"** → we build the rule (baseline) **before** any model,
  and change direction if the model doesn't beat it.
- **"No product-level Spanish price history."** → pass-through at **category** level with public price indices.
- **"Energy, wages and margins also move."** → controls + backtest on the 2024–25 cocoa shock as the main test.
- **"The agent is decoration."** → models are evaluated without the agent; the agent only calls tools.

### 3 Oct — Scope: one loop vs all 10 components
- **Belief:** 6 people × 2 h/week × 7 weeks ≈ 84 person-hours is tight.
- **Decision:** keep all 10 AI components, but every model first ships a v0 (≤ 4 person-hours) with a baseline and
  a metric; "cut depth, not breadth"; the core loop (Tier 1) must always work.
- **Why:** the project is graded in two courses; Claude Code writes the boilerplate so people spend time on data,
  decisions and evaluation.

### 4 Oct — Data reality check (Open Food Facts, Spain)
- **Found:** 358,677 products sold in Spain, but only **52,604 (14.7%) list ingredients**; 27,787 declare at least one
  percentage. Among those 52,604: 95% have a category, 94% nutrition.
- **Decision:** work on the 52,604; the 85% without ingredients are barcode-only entries, not a data bug (checked).
- **Why:** 52k well-described products are enough for every model.

### 4 Oct — Price data exists and overlaps
- **Found:** World Bank prices (1960 → now) and Spanish retail indices overlap for **141 months** (Dec 2014 → Aug 2026).
  Cocoa +145% in 2024 → Spanish chocolate +20% (2024) and +13% (2025). Eurostat switched classification in 2026:
  the old dataset stops in Dec 2025, so we use `prc_hicp_minr`.
- **Decision:** category-level pass-through is feasible for all five commodities.

### 6 Oct — Keep all five commodities
- **Found:** coffee has only 748 products; sunflower oil has no retail index of its own (Spanish "vegetable oils" is
  ~85% olive oil).
- **Decision:** keep all five. Sunflower oil gets a **derived index** (vegetable oils minus olive oil, using Eurostat
  weights). Checked: it shows the +97% Ukraine-war spike of April 2022, which plain vegetable oils don't.

### 6 Oct — Open Food Facts' own tags are not enough
- **Found:** OFF tags Catalan "farina de blat" (wheat flour) as corn flour, misses gluten and spelt as wheat, and
  mixes up "girasol" (oil vs seeds vs lecithin).
- **Decision:** our own ingredient → commodity linker (C1) is justified; the keyword rules are its **baseline**.

### 6 Oct — Declared percentages are relative to the parent
- **Found:** for sub-ingredients the label % is relative to the parent ("chocolate 20% (cocoa 70%)" = 14% of the
  product, not 70%).
- **Decision:** exposure uses OFF's estimate (share of the whole product); declared % only validates it.

### 7–9 Oct — Cloud course: everything on AWS Learner Lab
- **Found:** Learner Lab forbids creating IAM roles, has no Bedrock, Amplify or CloudFront, and allows only 10
  Lambdas at once.
- **Decision:** front end and API as Lambda containers; one shared `LabRole`; infrastructure as code without
  bootstrap; the agent uses an external free-tier LLM.

### 9 Oct — Exposure baseline works
- **Found:** median cocoa exposure: dark chocolate 66%, milk chocolate 22%, chocolate biscuits 9%, cocoa-hazelnut
  spreads 7%: plausible against real recipes.
- **Decision:** keyword-baseline exposure is good enough for the core loop until C1 beats it.

### 9 Oct — Price model v0 is weak (honest result)
- **Found:** it beats simple baselines only for cocoa and coffee, and only slightly. It underestimates big shocks:
  predicted +8% for Spanish chocolate from Dec 2023 to Aug 2026, where reality was +32%, because 2015–2023 had no shock like 2024.
- **Decision:** scenarios only use models that beat every baseline on held-out data (cocoa, coffee). We don't tune
  on the test period. v1 ideas: pool all EU countries for more data, longer lags.

### 9 Oct — Harvest data: yield is unusable
- **Found:** FAOSTAT back-computes area from an assumed yield (Ghana's yield rises every year while production
  halves). NASA POWER rainfall may drift around 2010.
- **Decision:** a bad harvest = production more than 10% below its 5-year average. Cross-check rainfall with CHIRPS
  before relying on it.

### 11 Oct — Add a consumer-side substitute finder
- **Decision:** "less-exposed alternatives" on every product page (same category, similar nutrition, lower exposure).
- **Why:** gives the product a consumer side next to the manufacturer-side reformulation copilot.

### 28 Oct — C2 % estimator: first model that clearly beats a rule
- **Found:** OFF's own % estimate can't be the baseline the plan named: on declared ingredients it is within
  0.5 pp of the label 67% of the time, because OFF computes it from the declared values (it saw the answer).
- **Decision:** evaluate against fair rules that never see the declared % (position rule, ingredient-in-category
  lookup) on held-out products; OFF's estimate is reported as a leaky reference only.
- **Result:** gradient-boosted trees, MAE 6.91 pp vs 9.29 for the best rule (−26%; −34% on commodity
  ingredients). First clear "AI beats a rule" result for the proof of concept.

### 28 Oct — C4 shock detector v0: climate adds signal, but "last year was bad" is hard to beat
- **Found:** with a rolling-origin test (train on past years only), the model reaches AUC 0.70 vs 0.49 for the
  base rate and the El Niño rule, but persistence (last harvest bad → this one too) scores 0.75: bad years cluster.
  A wetter previous season raises the risk, matching 2023's heavy rains and black-pod disease.
- **Decision:** keep the simple model as v0, report it honestly; v1 must beat persistence (disaster data, more
  producing countries). Forecast for the unpublished 2025 harvest: Côte d'Ivoire 21%, Ghana 59% risk.

### 19 Nov — C8 flavor embeddings v0: only base foods have flavor data
- **Found:** FooDB can't be downloaded by script (Cloudflare check). FlavorGraph (FlavorDB compounds, Apache-2.0)
  can, but only 417 of its 6,653 ingredients have compounds; refined sugars, oils and starches are missing or nearly
  empty (sugar 5 compounds, sunflower oil none). Its other 6,000 ingredients only have recipe co-occurrence, which
  measures what goes together, not what can replace what.
- **Decision:** TF-IDF compound vectors for the 417 base foods; refined ingredients are labelled flavor-neutral
  (true, and useful for C9: one neutral oil can replace another). LLM flavor descriptors for the rest are v1.
- **Result:** on 32 known substitutes, hit@5 22% vs 16% for similar names and 11% for same category: better than
  every baseline but weak. Good on herbs, spices, citrus and pulses; poor on meat, fish and sweeteners.

### 20 Nov — Every model reachable through the agent
- **Decision:** the agent gets three more tools: harvest_risk (C4), ingredient_functions (C6) and reformulate (C9,
  the Copilot), with two prompt rules (say the Copilot's nutrition is estimated; say harvest risk is indicative).
- **Result:** 97% task success on 30 scripted questions (88% on the earlier 24). All 6 new questions pass. Honest
  caveat: q01–q24 were seen while building the agent, so only q25–q30 are fresh; none of it is a held-out test.

---

## Beliefs we still have to test
| Belief | How we test it | If false |
|---|---|---|
| Our linker beats keyword matching | F1 on 300 hand-labelled ingredients (issue #6) | Keep the keyword rules |
| Pass-through can be learned at category level | v1 with EU-wide data, 2024 cocoa backtest | Show exposure only, with the historical episode as reference |
| Users act on a predicted range | Show the demo to retail buyers / classmates | Present it as an exposure map, not a forecast |

### 19 Nov - C6 function classifier v0: rules, embeddings and their union
- **Found:** 5-fold cross-validation over the 300 labelled ingredients (no separate test set exists): macro F1 most common label 0.015, keyword rules 0.416, MiniLM embeddings + logistic regression 0.479, hybrid (rules OR classifier) 0.536 (micro F1 0.524). The weakest labels are fat, flavour_ingredient and emulsifier (F1 about 0.44-0.46).
- **A choice made after seeing the folds:** the first hybrid also added the rules' fallback "other" (nothing matched) as if it were an opinion: macro F1 0.515, with "other" the weakest label (0.19). I changed it to ignore the fallback, because that is what the API serves (`models/functions/classify.py`) and the measured model must be the shipped one. That change was decided on the same 300 rows, so 0.536 is a little optimistic.
- **Decision:** ship the hybrid as v0 and say plainly that it is a modest result judged on 300 rows by cross-validation. v1 = a larger LLM-labelled training set (needs the Groq key), with the 300 as a real test set; then an agent tool for the Copilot (the API endpoint exists: `GET /ingredients/functions`).
### 19 Nov - C9 reformulation optimizer v0: a genetic algorithm that beats random search on size, not on pass rate
- **Found** (full data, 200 held-out products, 2,000 evaluations per method; run by Jordi's Claude Code): the GA gains more Nutri-Score points than random search (+7.95 vs +5.88 on the Nutri-Score goal, +9.87 vs +6.69 with both goals, and 9.4 vs 7.0 pp exposure cut), but the share of products with a valid improved reformulation is the same (97-98%). On the exposure goal the GA adds nothing over random search: the swap table already does the work.
- **The weak part:** points are gained on the optimizer's OWN estimated nutrition. That model beats the mean baseline on every nutrient (salt only barely: MAE 1.72 vs 1.79), but the Nutri-Score grade computed from estimated nutrients equals the grade from real nutrients only 45% of the time. Our Nutri-Score implementation agrees with OFF's grade 74.5% of the time (n=28,891); OFF may still serve an older version of the algorithm for many products, which I have not checked.
- **Decision:** present the Copilot's result as a direction and a relative gain, not as a new letter grade; the API says so in `caveats`. Not in v0: C7 BERT plausibility (the Lambda has no torch), C8 flavour check, price objective. v1 ideas: better salt and fibre profiles, a check against the version of the algorithm OFF uses, flavour from C8.
### 19 Nov - C3 graph + GNN v0: the graph does not beat text similarity (negative result)
- **Found** (full data, run by Jordi's Claude Code on CPU, ~10 min): graph of 15,872 ingredients and 50,265 products (559,078 product–ingredient edges), 1,018 known ingredient → commodity links from the keyword rules. On the 300 test ingredients (`linker_test.csv`, labelled by Claude Opus 5.5, never in the graph): GNN AUC 0.864 / macro F1 0.385; same model without the graph 0.844 / 0.475; **embedding similarity (the PLAN baseline) 0.942 / 0.633**; keyword rules 0.982 / 0.928.
- **Reading:** the text carries the signal. Co-occurrence in products adds a little ranking (AUC +0.02 over no graph) but hurts the thresholded F1: chocolate, sugar and wheat flour share products with almost everything, so neighbours are noisy. Validation AUC (on rule-labelled edges) was 0.944 and still rising at epoch 150, far above the 0.864 on test: either more epochs, or the rule-labelled edges are easier than the test texts. With only 1,018 positive links the model has little to learn from.
- **Useful part:** the "missing links" list (rules say none, GNN says a commodity) finds real multilingual terms the rules miss (*cioccolato fondente extra, kakavova masa, ciocolată, kakaóvaj, melkesjokolade*, *hvetemel* → wheat), with clear false positives too (*azúcar de caña integral* → wheat, *kaffe* → cocoa).
- **Decision:** report v0 as a negative result; nothing in the product uses it. Deviation from PLAN.md: GraphSAGE in plain torch, not PyTorch Geometric (no extra dependency). v1 ideas: use the GNN only to **propose** links for human review (or for C1's training set), weight edges by ingredient share instead of plain co-occurrence, and train on C1's LLM labels instead of the rules.
### 20 Nov - C7 trained as a SageMaker job: first real cloud training run
- **Found:** the first try failed after 134 s: the requirements let pip install transformers 5.x, which needs a newer torch than the AWS PyTorch 2.1 image, so it reported "PyTorch not found". Pinned `transformers<4.45` and `numpy<2` (#87), checked in a local env matching the image.
- **Result** (job `foodchain-ingredient-bert-20261120-175156`, Bosco's lab, ml.c5.xlarge): 10 epochs in 31 min of training, 2,022 billable seconds, ~$0.12. Same held-out test set as before: top-1 **28.2%**, top-5 **49.7%** vs bigram 15.1% / 34.4% (the earlier 5-epoch local run: 21.6% / 42.5%). Loss still falling at epoch 10 (3.61).
- **Decision:** this run is the C7 result in `RESULTS.md`. The 10 epochs were fixed before the run (loss still falling at 5), not chosen on the test set. The C1 linker job still waits for its LLM-labelled training files.

