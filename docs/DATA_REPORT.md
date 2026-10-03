# Data report

## Open Food Facts — Spain subset

Generated 2026-10-04 by `data/report_off_spain.py` from `${DATA_DIR}/clean/off_spain.parquet`.
Source: OFF Parquet export on Hugging Face (`openfoodfacts/product-database`, `food.parquet`),
filtered to `countries_tags` containing `en:spain`, non-obsolete, deduplicated on `code`.

| Metric | Products | % of all |
|---|---|---|
| Products sold in Spain | 358,677 | 100% |
| With a parsed ingredient list | 52,604 | 14.7% |
| With ≥1 declared ingredient % (on the label) | 27,787 | 7.7% |
| With OFF-estimated ingredient % | 52,602 | 14.7% |
| With declared or estimated % | 52,602 | 14.7% |

### Products containing each candidate commodity

| Commodity | OFF tags (any of) | Products | % of all | With ≥1 declared % |
|---|---|---|---|---|
| cocoa | `en:cocoa`, `en:chocolate` | 6,416 | 1.8% | 5,158 |
| coffee | `en:coffee` | 748 | 0.2% | 448 |
| sugar | `en:sugar` | 18,430 | 5.1% | 12,961 |
| wheat | `en:wheat`, `en:wheat-starch`, `en:wheat-gluten` | 9,638 | 2.7% | 7,108 |
| sunflower_oil | `en:sunflower-oil` | 8,764 | 2.4% | 6,766 |

### Notes

- "Declared %" means at least one ingredient (any nesting level) has a percentage on the label;
  it does not mean the commodity ingredient itself has a declared %.
- `ingredients_with_specified_percent_n` in the dump is unreliable (0 for products that do declare %),
  so percentages are read from the `ingredients` JSON instead.
- Commodity counts use OFF's normalized `ingredients_tags` (which include parent ingredients).
  They are an approximation for the Week 1 scope gate, not the output of the ingredient linker.
  Ingredients OFF could not recognize are missed; ambiguous ones ("vegetable oil") are not counted.
- Deliberately not counted: `en:added-sugar` (a group that includes glucose syrup, dextrose…),
  `en:sunflower-lecithin` (not oil), bare `en:sunflower` (oil or seeds?), `en:buckwheat` (not wheat).
