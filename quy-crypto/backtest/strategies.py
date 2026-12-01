"""Các chiến lược của quỹ. Mọi tín hiệu đều dịch 1 ngày (shift(1)) để không nhìn trước tương lai."""
from __future__ import annotations

import numpy as np
import pandas as pd


def buy_and_hold(px: pd.Series) -> pd.Series:
    return px.pct_change()


def funding_arbitrage(
    df: pd.DataFrame,
    fee: float = 0.0006,
    lookback: int = 7,
    entry: float = 0.0001,
    leverage: float = 1.0,
) -> pd.Series:
    """Cash-and-carry: mua spot + bán khống perp cùng giá trị, thu funding.

    - Vốn C chia đôi: C/2 mua spot, C/2 làm ký quỹ cho lệnh short perp (đòn bẩy 1x trên chân short).
      `leverage` nhân quy mô cả hai chân trên cùng vốn.
    - Chỉ mở vị thế khi funding trung bình `lookback` ngày trước đó > `entry`/ngày; ngược lại đứng ngoài.
    - Lãi/lỗ ngày trên vốn = 0,5 * leverage * (funding + lợi nhuận spot - lợi nhuận perp) - phí khi đổi trạng thái.
    - `fee` là phí cho 1 lần vào hoặc ra cả hai chân (taker + trượt giá, ước tính).
    """
    d = df.dropna(subset=["spot", "perp"]).copy()
    d["funding"] = d["funding"].fillna(0.0)
    signal = (d["funding"].rolling(lookback).mean() > entry).astype(float).shift(1).fillna(0.0)
    carry = d["funding"] + d["spot"].pct_change() - d["perp"].pct_change()
    turnover = signal.diff().abs().fillna(signal.iloc[0])
    ret = 0.5 * leverage * (signal * carry.fillna(0.0)) - 0.5 * leverage * turnover * fee
    return ret.rename("funding_arb")


def trend_following(
    prices: pd.DataFrame,
    fast: int = 20,
    slow: int = 100,
    vol_window: int = 30,
    target_vol: float = 0.40,
    max_weight: float = 0.25,
    fee: float = 0.001,
    allow_short: bool = False,
    eligible: pd.DataFrame | None = None,
    lag: int = 1,
) -> tuple[pd.Series, pd.DataFrame]:
    """Theo xu hướng trên nhiều coin, khối lượng theo mục tiêu biến động.

    - Tín hiệu: +1 khi SMA(fast) > SMA(slow) và giá > SMA(slow); -1 ngược lại nếu cho phép short; 0 nếu không.
    - Mỗi coin được cấp mức rủi ro bằng nhau: trọng số = target_vol / (biến động 30 ngày * số coin đang có dữ liệu),
      giới hạn ở `max_weight`, tổng đòn bẩy không quá 1.
    - Phí `fee` tính trên giá trị giao dịch mỗi ngày (taker 0,1% gồm trượt giá).
    - `eligible`: bảng True/False (ngày x coin) các coin được phép giao dịch, đã chọn bằng dữ liệu quá khứ.
    - `lag`: 1 cho backtest (quyết định hôm qua, nắm giữ hôm nay). Bot dùng 0 để lấy trọng số mục tiêu tính
      từ giá đóng cửa hôm nay; khi đó chuỗi lợi nhuận trả về không dùng được để đánh giá.
    """
    rets = prices.pct_change(fill_method=None)
    sma_f = prices.rolling(fast).mean()
    sma_s = prices.rolling(slow).mean()
    up = (sma_f > sma_s) & (prices > sma_s)
    sig = up.astype(float)
    if allow_short:
        down = (sma_f < sma_s) & (prices < sma_s)
        sig = sig - down.astype(float)
    if eligible is not None:
        sig = sig * eligible.reindex_like(sig).fillna(False).astype(float)
        n_live = eligible.sum(axis=1).clip(lower=1)
    else:
        n_live = prices.notna().sum(axis=1).clip(lower=1)
    vol = rets.rolling(vol_window).std() * np.sqrt(365)
    raw_w = (target_vol / vol).div(n_live, axis=0).clip(upper=max_weight) * sig
    gross = raw_w.abs().sum(axis=1)
    w = raw_w.div(gross.clip(lower=1.0), axis=0).fillna(0.0)
    w = w.shift(lag).fillna(0.0)  # lag=1: quyết định hôm qua, nắm giữ hôm nay
    turnover = w.diff().abs().sum(axis=1).fillna(w.abs().sum(axis=1))
    port = (w * rets.fillna(0.0)).sum(axis=1) - turnover * fee
    return port.rename("trend"), w


def core_hold(prices: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    """Danh mục lõi BTC/ETH, tái cân bằng hằng ngày theo tỷ trọng cố định (xấp xỉ tái cân bằng định kỳ)."""
    r = prices[list(weights)].pct_change().fillna(0.0)
    return (r * pd.Series(weights)).sum(axis=1).rename("core")


def combine(sleeves: dict[str, pd.Series], weights: dict[str, float]) -> pd.Series:
    """Ghép các chiến lược thành quỹ, tái cân bằng về tỷ trọng mục tiêu đầu mỗi tháng.

    Giữa hai lần tái cân bằng, tỷ trọng trôi theo lợi nhuận từng chiến lược. Phần trọng số còn thiếu so với 100% là tiền mặt (lãi 0%).
    """
    df = pd.concat(sleeves, axis=1).fillna(0.0)
    w0 = pd.Series(weights).reindex(df.columns).fillna(0.0)
    cash_w = 1.0 - float(w0.sum())
    month = df.index.to_period("M")
    alloc, cash, res = w0.copy(), cash_w, []
    for i in range(len(df)):
        if i > 0 and month[i] != month[i - 1]:
            nav = alloc.sum() + cash
            alloc, cash = w0 * nav, cash_w * nav
        before = alloc.sum() + cash
        alloc = alloc * (1 + df.iloc[i])
        res.append((alloc.sum() + cash) / before - 1)
    return pd.Series(res, index=df.index, name="fund")
