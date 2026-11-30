"""Chỉ số hiệu quả cho chuỗi lợi nhuận ngày (crypto giao dịch 365 ngày/năm)."""
from __future__ import annotations

import numpy as np
import pandas as pd

DAYS = 365


def equity(returns: pd.Series) -> pd.Series:
    return (1 + returns.fillna(0)).cumprod()


def max_drawdown(returns: pd.Series) -> float:
    eq = equity(returns)
    return float((eq / eq.cummax() - 1).min())


def summary(returns: pd.Series) -> dict:
    r = returns.dropna()
    if len(r) < 2:
        return {}
    years = len(r) / DAYS
    total = float(equity(r).iloc[-1])
    cagr = total ** (1 / years) - 1 if total > 0 else -1.0
    vol = float(r.std() * np.sqrt(DAYS))
    downside = float(r[r < 0].std() * np.sqrt(DAYS)) if (r < 0).sum() > 1 else np.nan
    mdd = max_drawdown(r)
    monthly = (1 + r).resample("ME").prod() - 1
    return {
        "Lợi nhuận lũy kế": total - 1,
        "CAGR": cagr,
        "Biến động năm": vol,
        "Sharpe": float(r.mean() * DAYS / vol) if vol > 0 else np.nan,
        "Sortino": float(r.mean() * DAYS / downside) if downside and downside > 0 else np.nan,
        "Drawdown lớn nhất": mdd,
        "Calmar": cagr / abs(mdd) if mdd < 0 else np.nan,
        "Tháng có lãi": float((monthly > 0).mean()),
    }


def table(results: dict[str, pd.Series]) -> pd.DataFrame:
    return pd.DataFrame({k: summary(v) for k, v in results.items()}).T
