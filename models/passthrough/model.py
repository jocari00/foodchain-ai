"""Price pass-through (C5): how much of a commodity price shock reaches Spanish shelf prices, and when.

Distributed-lag regression, one per commodity, on monthly log-changes (Δlog ≈ % change):

    Δretail_t = a + Σ_{k=0..L} b_k · Δcommodity_{t-k} + r · Δretail_{t-1} + f · Δfood_{t-1} + e_t

- retail    = Eurostat HICP index for the commodity's category in Spain (e.g. chocolate)
- commodity = World Bank price in EUR (main series)
- food      = Spanish food HICP (control for general food inflation)

Pure numpy, no state: train.py fits it, the API loads the saved coefficients.
"""

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass
class PassThrough:
    commodity: str
    lags: int
    intercept: float
    b: list[float]          # b[k] = effect of the commodity change k months ago
    r: float                # persistence of retail changes
    f: float                # effect of last month's food inflation

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "PassThrough":
        return cls(**d)


def monthly_frame(retail: pd.Series, commodity: pd.Series, food: pd.Series) -> pd.DataFrame:
    """Align three monthly level series (DatetimeIndex) and turn them into log-changes."""
    df = pd.concat({"retail": retail, "commodity": commodity, "food": food}, axis=1).sort_index()
    return np.log(df).diff()


def design(df: pd.DataFrame, lags: int, use_commodity: bool = True) -> tuple[pd.DataFrame, pd.Series]:
    """Regressors X and target y for months where every regressor exists."""
    cols = {"const": 1.0, "retail_lag1": df["retail"].shift(1), "food_lag1": df["food"].shift(1)}
    if use_commodity:
        for k in range(lags + 1):
            cols[f"commodity_lag{k}"] = df["commodity"].shift(k)
    X = pd.DataFrame(cols, index=df.index)
    data = pd.concat([X, df["retail"].rename("y")], axis=1).dropna()
    return data.drop(columns="y"), data["y"]


def fit(df: pd.DataFrame | list[pd.DataFrame], lags: int, commodity: str, use_commodity: bool = True) -> PassThrough:
    """OLS on one country's frame, or pooled over several countries' frames (same coefficients for all;
    lags are built inside each country, never across two)."""
    parts = [design(d, lags, use_commodity) for d in (df if isinstance(df, list) else [df])]
    X, y = pd.concat([p[0] for p in parts]), pd.concat([p[1] for p in parts])
    coef, *_ = np.linalg.lstsq(X.to_numpy(), y.to_numpy(), rcond=None)
    c = dict(zip(X.columns, coef))
    b = [c.get(f"commodity_lag{k}", 0.0) for k in range(lags + 1)] if use_commodity else [0.0]
    return PassThrough(commodity, lags if use_commodity else 0, c["const"], b, c["retail_lag1"], c["food_lag1"])


def predict_one_step(m: PassThrough, df: pd.DataFrame) -> pd.Series:
    """Next-month retail change using actual past values (honest: only information available at t-1,
    plus the commodity price of month t, which is published before the retail index)."""
    X, _ = design(df, m.lags, use_commodity=True)
    b = np.array(m.b + [0.0] * (m.lags + 1 - len(m.b)))
    pred = m.intercept + m.r * X["retail_lag1"] + m.f * X["food_lag1"]
    for k in range(m.lags + 1):
        pred = pred + b[k] * X[f"commodity_lag{k}"]
    return pred


def simulate(m: PassThrough, df: pd.DataFrame, start: pd.Timestamp) -> pd.Series:
    """Dynamic forecast of the retail index level from `start` (exclusive), feeding back the model's own
    retail changes: given only the commodity path (and food), what would shelf prices have done?"""
    months = df.index[df.index > start]
    last = df.loc[:start, "retail"].iloc[-1]
    level, out = 1.0, {}
    for t in months:
        pos = df.index.get_loc(t)
        dc = [df["commodity"].iloc[pos - k] for k in range(m.lags + 1)]
        step = m.intercept + m.r * last + m.f * df["food"].iloc[pos - 1] + sum(bk * c for bk, c in zip(m.b, dc))
        level *= float(np.exp(step))
        out[t] = level
        last = step
    return pd.Series(out)


def impulse_response(m: PassThrough, shock_pct: float, horizon: int = 12) -> list[float]:
    """Cumulative % change of the shelf price, month by month, after a permanent commodity price
    change of `shock_pct` % in month 0, everything else unchanged (intercept and food set to 0)."""
    shock = np.log1p(shock_pct / 100)
    dretail, cum, path = 0.0, 0.0, []
    for t in range(horizon + 1):
        dc = [shock if k == t else 0.0 for k in range(m.lags + 1)]  # a one-time jump in the price level
        dretail = m.r * dretail + sum(bk * c for bk, c in zip(m.b, dc))
        cum += dretail
        path.append(float(np.expm1(cum) * 100))
    return path


def long_run_elasticity(m: PassThrough) -> float:
    """% shelf-price change per 1% permanent commodity change, once all lags have played out."""
    return float(sum(m.b) / (1 - m.r)) if m.r < 1 else float("nan")
