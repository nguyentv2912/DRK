"""Các thay đổi theo quyết định hội đồng cố vấn (biên bản cuộc họp số 1)."""
from __future__ import annotations

import numpy as np
import pandas as pd

import strategies as st


def point_in_time_universe(qvol: pd.DataFrame, close: pd.DataFrame, top: int = 12, min_history: int = 100) -> pd.DataFrame:
    """Mỗi đầu tháng chọn `top` coin có khối lượng USDT trung bình 30 ngày lớn nhất, chỉ dùng dữ liệu đến hôm trước.

    Coin phải có ít nhất `min_history` ngày giao dịch. Kết quả: bảng True/False theo ngày x coin.
    """
    vol30 = qvol.rolling(30, min_periods=20).mean().shift(1)
    hist = close.notna().cumsum().shift(1)
    month_start = close.index.to_series().dt.to_period("M").ne(close.index.to_series().dt.to_period("M").shift(1))
    elig = pd.DataFrame(False, index=close.index, columns=close.columns)
    current = pd.Series(False, index=close.columns)
    for ts in close.index:
        if month_start[ts]:
            v = vol30.loc[ts].where(hist.loc[ts] >= min_history)
            current = pd.Series(False, index=close.columns)
            current[v.dropna().nlargest(top).index] = True
        elig.loc[ts] = current
    return elig


def core_with_regime(core_ret: pd.Series, btc: pd.Series, full: float = 0.35, reduced: float = 0.15,
                     sma: int = 200, fee: float = 0.001) -> pd.Series:
    """Quyết định 1: BTC dưới SMA200 (giá hôm qua) thì Core chỉ giữ reduced/full vốn, phần còn lại thành tiền mặt.

    Trả về lợi nhuận của danh mục Core tính trên phần vốn đã cấp cho Core (35%).
    """
    risk_on = (btc > btc.rolling(sma).mean()).shift(1).fillna(False)
    scale = pd.Series(np.where(risk_on, 1.0, reduced / full), index=btc.index)
    switch = scale.diff().abs().fillna(0.0)
    return (scale * core_ret.fillna(0.0) - switch * fee).rename("core_regime"), scale


def risk_budget_weights(sleeves: dict[str, pd.Series], arb_weight: float = 0.40, risky_total: float = 0.55,
                        window: int = 90, core_cap: float = 0.35) -> pd.DataFrame:
    """Quyết định 2: Arbitrage giữ cố định 40% vốn. 55% còn lại chia cho Core và Trend sao cho rủi ro hai bên
    bằng nhau (nghịch đảo biến động 90 ngày, dữ liệu đến hôm trước). Core tối đa 35% vốn.
    Như vậy Core chiếm khoảng một nửa rủi ro quỹ thay vì khoảng 80%.
    """
    vol = pd.DataFrame({k: sleeves[k].rolling(window, min_periods=30).std() for k in ["core", "trend"]}).shift(1)
    inv = 1 / vol.replace(0, np.nan)
    w_core = (risky_total * inv["core"] / inv.sum(axis=1)).clip(upper=core_cap)
    w_trend = risky_total - w_core
    w = pd.DataFrame({"core": w_core, "funding_arb": arb_weight, "trend": w_trend})
    return w.fillna({"core": risky_total / 2, "trend": risky_total / 2})


def combine_dynamic(sleeves: dict[str, pd.Series], weights: pd.DataFrame) -> pd.Series:
    """Như strategies.combine nhưng tỷ trọng mục tiêu mỗi tháng lấy từ `weights` vào ngày đầu tháng."""
    df = pd.concat(sleeves, axis=1).fillna(0.0)
    weights = weights.reindex(df.index).ffill().fillna(0.0)[df.columns]
    month = df.index.to_period("M")
    w0 = weights.iloc[0]
    alloc, cash = w0.copy(), 1 - w0.sum()
    res = []
    for i in range(len(df)):
        if i > 0 and month[i] != month[i - 1]:
            nav = alloc.sum() + cash
            w0 = weights.iloc[i]
            alloc, cash = w0 * nav, (1 - w0.sum()) * nav
        before = alloc.sum() + cash
        alloc = alloc * (1 + df.iloc[i])
        res.append((alloc.sum() + cash) / before - 1)
    return pd.Series(res, index=df.index, name="fund")


def risk_share(sleeves: dict[str, pd.Series], weights) -> pd.Series:
    """Phần đóng góp vào biến động của quỹ của từng danh mục (có tính tương quan)."""
    df = pd.concat(sleeves, axis=1).dropna()
    if isinstance(weights, pd.DataFrame):
        w = weights.reindex(df.index).ffill().mean()[df.columns]
    else:
        w = pd.Series(weights)[df.columns]
    cov = df.cov()
    port_var = float(w @ cov @ w)
    contrib = w * (cov @ w) / port_var
    return contrib


def grid_trend(prices, elig, start, end, fee):
    rows = []
    for fast, slow in [(10, 50), (20, 50), (20, 100), (50, 100), (50, 200), (10, 100)]:
        r, _ = st.trend_following(prices, fast=fast, slow=slow, fee=fee, eligible=elig)
        r = r.loc[start:end]
        sh = r.mean() / r.std() * np.sqrt(365) if r.std() > 0 else np.nan
        rows.append({"fast": fast, "slow": slow, "sharpe": sh})
    return pd.DataFrame(rows).sort_values("sharpe", ascending=False)


def grid_arb(uni, symbols, start, end, fee):
    rows = []
    for entry in [0.0, 0.00005, 0.0001, 0.0002, 0.0003]:
        r = pd.concat({s: st.funding_arbitrage(uni[s], fee=fee, entry=entry) for s in symbols}, axis=1).mean(axis=1)
        r = r.loc[start:end]
        sh = r.mean() / r.std() * np.sqrt(365) if r.std() > 0 else np.nan
        rows.append({"entry": entry, "sharpe": sh, "lai_nam": r.mean() * 365})
    return pd.DataFrame(rows).sort_values("sharpe", ascending=False)
