# System sketch — FoodChain AI

**We are building** a commodity-shock radar for Spanish supermarket products, **for** consumers and retailers,
**so they can** see which products a price jump will hit, by how much, and switch to less-exposed alternatives
before the shelf price moves.

## The drawing

```mermaid
flowchart LR
  subgraph D["1 · Data sources"]
    OFF["Open Food Facts<br/>358k products sold in Spain"]
    WB["World Bank<br/>monthly commodity prices"]
    EU["Eurostat<br/>Spanish retail price indices"]
    CL["FAOSTAT · NOAA · NASA<br/>harvests, El Niño, rainfall"]
  end
  subgraph P["2 · Processing"]
    PR["Filter Spain, split ingredients,<br/>clean, store as Parquet (DuckDB)"]
  end
  subgraph A["3 · AI"]
    L["C1 Linker<br/>ingredient → commodity"]
    E["C2 % estimator<br/>share of each ingredient"]
    PT["C5 Price pass-through<br/>commodity → shelf price"]
    SH["C4 Supply-shock detector<br/>harvest risk"]
    SU["Substitute finder"]
    CP["Reformulation copilot<br/>C6 · C7 · C8 · C9 · C3"]
    AG["C10 Agent<br/>calls the models as tools"]
  end
  subgraph O["4 · Output"]
    OUT["Exposed products, exposure %,<br/>price impact, alerts, alternatives"]
  end
  subgraph U["5 · User"]
    US["Shopper · retail buyer · brand analyst"]
  end
  OFF --> PR
  WB --> PR
  EU --> PR
  CL --> PR
  PR --> L --> E
  E --> PT
  E --> SU
  E --> CP
  PR --> SH
  PT --> AG
  SH --> AG
  SU --> AG
  CP --> AG
  AG --> OUT --> US
```

## Each component

| Component | What it is | Exists / Build | Where we learned it | Done before? | Riskiest assumption | Status today |
|---|---|---|---|---|---|---|
| Data sources | Open Food Facts, World Bank prices, Eurostat indices, FAOSTAT + NOAA + NASA climate | E | Databases, APIs | Partly | Spanish category price indices reflect our products' prices | Ingested |
| Processing | Filter Spain, split ingredients, link to commodities, exposure table | B | Databases, programming | Partly | Ingredient text is consistent enough to parse | Running |
| C1 Linker | Ingredient text → commodity (multilingual) | B | ML / DL (NLP) | No | A trained model beats keyword rules | Keyword baseline running; model waits on labels (#6) |
| C2 % estimator | How much of a product each ingredient is | B | ML | No | Products that declare % represent the rest | Not started |
| C5 Pass-through | How a commodity price change reaches the shelf, with lag | B | ML, statistics | No | Past pass-through predicts the next shock | v0 trained, weak (see `RESULTS.md`) |
| C4 Shock detector | Harvest risk from climate in producing countries | B | ML | No | Climate signals predict bad harvests with ~60 years of data | Data ready |
| Substitute finder | Same category, similar nutrition, lower exposure | B | ML (similarity) | No | Shoppers accept nutrition-similar alternatives | Planned |
| Reformulation copilot | Ingredient swaps that keep function and flavour | B | ML, optimisation | No | Function and flavour data are good enough | Planned |
| C10 Agent | LLM that calls our models as tools and explains | E (LLM) + B (tools, control logic) | APIs, cloud | No | It stays faithful to the models and refuses when data is missing | Needs an API key |
| Output | Ranked exposed products, exposure %, price impact, alerts, alternatives | B | Visualisation, web | Partly | Users understand an estimate, not a forecast | Scenario page running |
| User | Shoppers, retail buyers, brand analysts | n/a | n/a | No | Someone changes a decision because of it | To validate |

## Answers to the challenge questions

| Question | Our answer |
|---|---|
| Hardest technical piece? | The price pass-through: v0 underestimates big shocks (Spanish chocolate, Dec 2023 → Aug 2026: +8% predicted vs +32% real) |
| Data we don't have, and the plan if we never get it? | Product-level price history → we use category price indices. Labels for the linker → we hand-label 300 ingredients |
| What if the model is only 60% accurate? | The exposure ranking (which products are most exposed) stays useful; prices are shown as estimates, and scenarios only use models that beat their baselines |
| The assumption that kills it if false? | That commodity costs move shelf prices enough to matter. The 2024 cocoa episode supports it: cocoa +145% in 2024, Spanish chocolate +35% by Dec 2025 (+20% in 2024, +13% in 2025) |

Decisions and the reasons behind them: `docs/LOG.md`. Full plan: `docs/PLAN.md`.
