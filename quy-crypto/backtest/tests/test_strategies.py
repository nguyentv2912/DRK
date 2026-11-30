import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import metrics  # noqa: E402
import strategies as st  # noqa: E402


def _idx(n):
    return pd.date_range("2024-01-01", periods=n, freq="D")


def test_trend_has_no_lookahead():
    # Giá tăng vọt ngày cuối: trọng số ngày cuối không được phép đã biết điều đó
    p = pd.DataFrame({"A": np.r_[np.linspace(100, 200, 199), 400.0]}, index=_idx(200))
    r1, w1 = st.trend_following(p, slow=50)
    p2 = p.copy(); p2.iloc[-1] = 50.0
    r2, w2 = st.trend_following(p2, slow=50)
    pd.testing.assert_series_equal(w1.iloc[-1], w2.iloc[-1])


def test_funding_arb_earns_funding_when_prices_move_together():
    n = 60
    px = pd.Series(np.linspace(100, 150, n), index=_idx(n))
    df = pd.DataFrame({"spot": px, "perp": px, "funding": 0.0003})
    r = st.funding_arbitrage(df, fee=0.0, lookback=7, entry=0.0001)
    # Sau khi tín hiệu bật (ngày 8), mỗi ngày lãi = 0,5 * 0,03%
    assert np.allclose(r.iloc[10:], 0.5 * 0.0003)


def test_combine_keeps_cash_flat():
    n = 40
    s = {"a": pd.Series(0.01, index=_idx(n))}
    f = st.combine(s, {"a": 0.5})
    # Ngày đầu: 50% tăng 1% => quỹ tăng 0,5%
    assert abs(f.iloc[0] - 0.005) < 1e-12


def test_metrics_drawdown():
    r = pd.Series([0.1, -0.5, 0.2], index=_idx(3))
    assert abs(metrics.max_drawdown(r) + 0.5) < 1e-12


def test_universe_uses_only_past_volume():
    import council as cc
    idx = pd.date_range("2024-01-01", periods=200, freq="D")
    close = pd.DataFrame({"A": 1.0, "B": 1.0}, index=idx)
    qvol = pd.DataFrame({"A": 100.0, "B": 1.0}, index=idx)
    qvol.loc["2024-07-01":, "B"] = 1e9  # B bùng nổ từ 1/7: tháng 7 chưa được biết trước
    e = cc.point_in_time_universe(qvol, close, top=1, min_history=10)
    assert e.loc["2024-07-01", "A"] and not e.loc["2024-07-01", "B"]
