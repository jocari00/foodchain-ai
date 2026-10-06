---
name: commodity-mapping
description: Use when mapping food ingredients to commodities, computing a product's commodity exposure, or working with commodity price and retail price index data (World Bank prices, Eurostat HICP). Defines the commodity taxonomy, exposure formula and data sources.
---

# Ingredients → commodities → prices

## Commodity taxonomy (v1)
Source of truth: `data/taxonomy/commodities.yaml`. Initial set (final scope decided at the Week 1 gate):
- `cocoa` — cocoa mass, cocoa butter, cocoa powder, chocolate
- `coffee` — coffee, instant coffee, coffee extract
- `sugar` — sugar, cane sugar, beet sugar (NOT sweeteners, NOT honey)
- `wheat` — wheat flour, semolina, wheat starch, gluten
- `sunflower_oil` — sunflower oil, high-oleic sunflower oil
- `none` — everything else (water, salt, additives, other crops)

Rules:
- Derived ingredients map to their source commodity (cocoa butter → cocoa).
- Ambiguous ingredients ("vegetable oil") → `none` unless the type is stated; record them for review.
- Multilingual: Spanish, Catalan and English ingredient names must all map.

## Exposure formula
`exposure(product, commodity) = Σ percentage of ingredients linked to that commodity` (top-level + sub-ingredients, without double counting), in [0, 100].
Store per product: exposure per commodity, share from declared vs estimated percentages.

## Price data
- Commodity prices: World Bank commodity price data ("Pink Sheet"), monthly → `${DATA_DIR}/clean/commodity_prices.parquet` (columns: `date`, `commodity`, `price`, `unit`).
- Retail prices: Eurostat HICP sub-indices (ECOICOP food categories, e.g. chocolate) for Spain and EU, monthly → `${DATA_DIR}/clean/hicp.parquet`.
  - Use dataset `prc_hicp_minr` (ECOICOP ver.2, Dec 2014 → present). The old `prc_hicp_midx` stopped in Dec 2025.
  - Codes: cocoa → `CP01185` (chocolate, cocoa products), coffee → `CP01220`, sugar → `CP01181`, wheat → `CP01113` (bread and bakery). Sunflower oil has no index of its own: derive "vegetable oils excl. olive oil" from `CP01151` and `CP011513` with HICP item weights (`prc_hicp_iw`); method in `data/taxonomy/commodities.yaml`.
  - World Bank prices are USD, HICP is EUR: convert with the monthly EUR/USD rate.
- Verify series availability and date overlap before building models; record findings in `docs/DATA_REPORT.md`.

## Price impact (how the pieces combine)
`estimated price change(product) ≈ category pass-through(commodity shock, lag) × product exposure share`
Be explicit in the UI and slides that pass-through is estimated at category level and scaled by product exposure.
