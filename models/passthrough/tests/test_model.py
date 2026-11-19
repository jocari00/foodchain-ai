"""Pass-through math on synthetic data where the true answer is known."""

import numpy as np
import pandas as pd
import pytest

from model import PassThrough, fit, impulse_response, long_run_elasticity, monthly_frame, predict_one_step, simulate

TRUE = dict(intercept=0.001, b=[0.05, 0.10, 0.05], r=0.3, f=0.2)


def synthetic(n=240, noise=0.0, seed=0) -> pd.DataFrame:
    """Log-change frame generated exactly by the model equation (lags=2)."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2000-01-01", periods=n, freq="MS")
    dc = rng.normal(0, 0.05, n)
    dfood = rng.normal(0.002, 0.003, n)
    dr = np.zeros(n)
    for t in range(3, n):
        dr[t] = (TRUE["intercept"] + TRUE["r"] * dr[t - 1] + TRUE["f"] * dfood[t - 1]
                 + sum(TRUE["b"][k] * dc[t - k] for k in range(3)) + rng.normal(0, noise))
    return pd.DataFrame({"retail": dr, "commodity": dc, "food": dfood}, index=idx).iloc[3:]


def test_fit_recovers_true_coefficients():
    m = fit(synthetic(), lags=2, commodity="x")
    assert m.b == pytest.approx(TRUE["b"], abs=1e-9)
    assert (m.r, m.f, m.intercept) == pytest.approx((TRUE["r"], TRUE["f"], TRUE["intercept"]), abs=1e-9)


def test_pooled_fit_recovers_shared_coefficients():
    # Two countries driven by the same equation; lags must not run from the end of one country into the next.
    m = fit([synthetic(seed=1), synthetic(n=120, seed=2)], lags=2, commodity="x")
    assert m.b == pytest.approx(TRUE["b"], abs=1e-9)
    assert (m.r, m.f, m.intercept) == pytest.approx((TRUE["r"], TRUE["f"], TRUE["intercept"]), abs=1e-9)


def test_one_step_prediction_is_exact_without_noise():
    df = synthetic()
    m = fit(df, lags=2, commodity="x")
    pred = predict_one_step(m, df).dropna()
    assert np.allclose(pred, df["retail"].reindex(pred.index), atol=1e-12)


def test_simulation_reproduces_the_path_without_noise():
    df = synthetic()
    m = fit(df, lags=2, commodity="x")
    start = df.index[100]
    sim = simulate(m, df, start)
    actual = np.exp(df.loc[df.index > start, "retail"].cumsum())
    assert np.allclose(sim.values, actual.values, rtol=1e-9)


def test_impulse_response_and_long_run():
    m = PassThrough("x", lags=1, intercept=0.5, b=[0.1, 0.1], r=0.0, f=0.9)  # intercept/food ignored in the IRF
    path = impulse_response(m, shock_pct=10, horizon=3)
    expected_cum = 0.2 * np.log(1.1)  # b0 + b1, no persistence
    assert path[0] == pytest.approx(np.expm1(0.1 * np.log(1.1)) * 100)
    assert path[-1] == pytest.approx(np.expm1(expected_cum) * 100)
    assert long_run_elasticity(m) == pytest.approx(0.2)
    assert long_run_elasticity(PassThrough("x", 0, 0, [0.1], 0.5, 0)) == pytest.approx(0.2)  # 0.1 / (1 - 0.5)


def test_negative_shock_lowers_prices():
    m = PassThrough("x", lags=0, intercept=0, b=[0.2], r=0.0, f=0)
    assert impulse_response(m, -30, 6)[-1] < 0


def test_monthly_frame_is_log_changes():
    idx = pd.date_range("2020-01-01", periods=3, freq="MS")
    df = monthly_frame(pd.Series([100, 110, 121], idx), pd.Series([1, 2, 4], idx), pd.Series([1, 1, 1], idx))
    assert df["retail"].iloc[1:].tolist() == pytest.approx([np.log(1.1)] * 2)
    assert df["commodity"].iloc[1:].tolist() == pytest.approx([np.log(2)] * 2)


def test_round_trip_dict():
    m = PassThrough("cocoa", 2, 0.1, [0.1, 0.2, 0.3], 0.4, 0.5)
    assert PassThrough.from_dict(m.to_dict()) == m
