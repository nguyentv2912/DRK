"""Chạy backtest các chiến lược của quỹ trên dữ liệu thật Binance.

Ví dụ:
    python run_backtest.py                       # mặc định 2020-01-01 đến 2026-10-31
    python run_backtest.py --start 2022-01-01 --fee-trend 0.0015
"""
from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import data
import metrics
import strategies as st

UNIVERSE = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT",
            "DOGEUSDT", "AVAXUSDT", "LINKUSDT", "LTCUSDT", "DOTUSDT", "TRXUSDT"]
ARB = ["BTCUSDT", "ETHUSDT"]
FUND_WEIGHTS = {"core": 0.35, "funding_arb": 0.35, "trend": 0.25}  # 5% còn lại là tiền mặt / quỹ cơ hội


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2020-01-01")
    ap.add_argument("--end", default="2026-10-31")
    ap.add_argument("--fee-arb", type=float, default=0.0006, help="phí 1 lần vào/ra cả hai chân arbitrage")
    ap.add_argument("--fee-trend", type=float, default=0.001, help="phí trên giá trị giao dịch trend")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "ket_qua"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(exist_ok=True)

    print("Tải dữ liệu Binance...")
    uni = data.load_universe(UNIVERSE, a.start, a.end)
    spot = pd.DataFrame({s: d["spot"] for s, d in uni.items()})
    idx = spot.index

    # Arbitrage funding: chia đều cho BTC và ETH
    arb = pd.concat({s: st.funding_arbitrage(uni[s], fee=a.fee_arb) for s in ARB}, axis=1).reindex(idx).fillna(0.0)
    arb_ret = arb.mean(axis=1).rename("funding_arb")

    trend_ret, trend_w = st.trend_following(spot, fee=a.fee_trend)
    core_ret = st.core_hold(spot, {"BTCUSDT": 0.6, "ETHUSDT": 0.4})
    btc_ret = st.buy_and_hold(spot["BTCUSDT"]).rename("btc")

    first = idx[100]  # bỏ 100 ngày đầu để chỉ báo trend có đủ dữ liệu
    sleeves = {"core": core_ret, "funding_arb": arb_ret, "trend": trend_ret}
    fund_ret = st.combine({k: v.loc[first:] for k, v in sleeves.items()}, FUND_WEIGHTS)

    results = {
        "Quỹ (35/35/25 + 5% tiền mặt)": fund_ret,
        "Core BTC/ETH 60/40": core_ret.loc[first:],
        "Arbitrage funding BTC+ETH": arb_ret.loc[first:],
        "Trend-following 12 coin": trend_ret.loc[first:],
        "Mua và giữ BTC": btc_ret.loc[first:],
    }
    tbl = metrics.table(results)
    pct = ["Lợi nhuận lũy kế", "CAGR", "Biến động năm", "Drawdown lớn nhất", "Tháng có lãi"]
    show = tbl.copy()
    for c in show.columns:
        show[c] = show[c].map(lambda v, c=c: f"{v:.1%}" if c in pct else f"{v:.2f}")
    print(f"\nGiai đoạn {first.date()} đến {idx[-1].date()}\n")
    print(show.to_string())
    tbl.to_csv(out / "chi_so.csv", encoding="utf-8-sig")

    yearly = pd.DataFrame({k: (1 + v).groupby(v.index.year).prod() - 1 for k, v in results.items()})
    print("\nLợi nhuận theo năm:\n")
    print(yearly.map(lambda v: f"{v:.1%}").to_string())
    yearly.to_csv(out / "theo_nam.csv", encoding="utf-8-sig")

    eq = pd.DataFrame({k: metrics.equity(v) for k, v in results.items()})
    eq.to_csv(out / "equity.csv", encoding="utf-8-sig")
    fig, ax = plt.subplots(2, 1, figsize=(12, 8), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    colors = {"Quỹ (35/35/25 + 5% tiền mặt)": "#FF5A1F", "Mua và giữ BTC": "#9AA0A8"}
    for k in eq:
        ax[0].plot(eq.index, eq[k], label=k, lw=2.4 if k in colors else 1.2, color=colors.get(k))
    ax[0].set_yscale("log"); ax[0].set_ylabel("Giá trị 1 USD (thang log)"); ax[0].legend(frameon=False, fontsize=9)
    ax[0].set_title("Backtest chiến lược quỹ trên dữ liệu Binance")
    for k in ["Quỹ (35/35/25 + 5% tiền mặt)", "Mua và giữ BTC"]:
        e = eq[k]; ax[1].fill_between(e.index, e / e.cummax() - 1, 0, alpha=0.5, label=k, color=colors[k])
    ax[1].set_ylabel("Drawdown"); ax[1].legend(frameon=False, fontsize=9)
    for a_ in ax:
        a_.spines[["top", "right"]].set_visible(False); a_.grid(alpha=0.2)
    fig.tight_layout(); fig.savefig(out / "equity.png", dpi=150)
    print(f"\nĐã lưu kết quả vào {out}")


if __name__ == "__main__":
    main()
