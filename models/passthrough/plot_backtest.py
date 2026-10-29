"""Demo chart: the 2024 cocoa spike vs Spanish chocolate shelf prices, and what the C5 model predicted.

All series indexed to Dec 2023 = 100 on one axis (no dual axes). Static PNG for slides and the README.
Colors: reference palette slots 1-3 (validated with the dataviz skill's validator: all checks pass; aqua is
below 3:1 contrast on the light surface, so every line is directly labelled).

Run from the repo root after train.py:  python models/passthrough/plot_backtest.py [commodity]
"""

import os
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "data"))
import storage  # noqa: E402

MODELS_DIR = os.getenv("MODELS_DIR", "./models").rstrip("/")
BASE = pd.Timestamp("2023-12-01")
LABELS = {"cocoa": "chocolate", "coffee": "coffee", "sugar": "sugar", "wheat": "bread", "sunflower_oil": "vegetable oils (excl. olive)"}

SURFACE, TEXT, TEXT_2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e6e5e0"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"


def main(commodity: str = "cocoa"):
    con = storage.connect()
    back = con.sql(f"SELECT * FROM '{MODELS_DIR}/passthrough/artifacts/backtest.parquet' WHERE commodity = '{commodity}'").df()
    prices = con.sql(f"""
        SELECT date, price_eur FROM '{storage.path('clean', 'commodity_prices.parquet')}'
        WHERE commodity = '{commodity}' AND is_main AND date >= '{BASE.date()}' ORDER BY date
    """).df().set_index("date")["price_eur"]

    back = back.set_index("date").sort_index()
    start = pd.Series({BASE: 100.0})
    series = {
        f"World {commodity} price (EUR)": (pd.concat([start, prices / prices[BASE] * 100]), ORANGE, "-"),
        f"Spanish {LABELS[commodity]} shelf price": (pd.concat([start, back["actual_index"] * 100]), BLUE, "-"),
        "Model prediction (C5 v1)": (pd.concat([start, back["simulated_index"] * 100]), AQUA, "--"),
    }
    end = back.index.max()
    for name, (s, *_rest) in series.items():
        series[name] = (s[s.index <= end], *_rest)

    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=150)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    for name, (s, color, style) in series.items():
        ax.plot(s.index, s.values, color=color, linewidth=2, linestyle=style, label=name, solid_capstyle="round")

    # Direct labels at the line ends (identity never by color alone), pushed apart so they never overlap.
    ends = sorted(((s.iloc[-1], s.index[-1]) for s, *_ in series.values()), key=lambda e: e[0])
    lo, hi = ax.get_ylim()
    gap, placed = (hi - lo) * 0.045, []
    for value, date in ends:
        y = max(value, placed[-1] + gap) if placed else value
        placed.append(y)
        ax.annotate(f"{value:.0f}", (date, value), xytext=(date + pd.Timedelta(days=12), y), textcoords="data", va="center", ha="left",
                    fontsize=10, color=TEXT, annotation_clip=False)

    ax.axhline(100, color=TEXT_2, linewidth=0.8, linestyle=":")
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ["top", "right", "left"]:
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, labelsize=9, length=0)
    ax.set_ylabel("Index, Dec 2023 = 100", color=TEXT_2, fontsize=10)
    ax.set_title(f"{commodity.capitalize()} price shock vs Spanish {LABELS[commodity]} prices, Dec 2023 – {end:%b %Y}",
                 loc="left", color=TEXT, fontsize=13, pad=14)
    ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=TEXT)
    fig.text(0.01, 0.01, "Sources: World Bank Pink Sheet (EUR via Eurostat FX), Eurostat HICP Spain. "
             "Model: distributed-lag OLS trained on 2015–2023, simulated from Dec 2023 given only commodity prices.",
             color=TEXT_2, fontsize=7.5)
    fig.tight_layout(rect=(0, 0.03, 0.97, 1))

    out = ROOT / "docs" / "figures" / f"{commodity}_backtest.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print(f"Wrote {out}")


if __name__ == "__main__":
    main(*sys.argv[1:])
