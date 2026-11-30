"""Chạy lại backtest theo 4 quyết định của hội đồng cố vấn (biên bản cuộc họp số 1).

1. Bộ lọc SMA200: BTC dưới SMA200 thì Core giảm từ 35% xuống 15% vốn.
2. Phân bổ theo ngân sách rủi ro: Arbitrage 40%, Core và Trend chia 55% sao cho rủi ro bằng nhau.
3. Bỏ thiên lệch người sống sót: chọn 12 coin mỗi tháng theo khối lượng quá khứ, từ danh sách có cả coin đã chết.
4. Kiểm tra ngoài mẫu: chọn tham số trên 2020-2023, kiểm tra trên 2024-2026.
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import council as cc
import data
import metrics
import strategies as st
from run_backtest import ARB, FUND_WEIGHTS, UNIVERSE

START, END = "2020-01-01", "2026-10-31"
IS_END, OOS_START = "2023-12-31", "2024-01-01"
# Các coin từng nằm trong nhóm lớn nhưng đã sập, bị hủy niêm yết, đổi tên, hoặc tụt hạng
DEAD_OR_FADED = ["LUNAUSDT", "FTTUSDT", "WAVESUSDT", "MATICUSDT", "SRMUSDT", "EOSUSDT", "BCHUSDT", "ETCUSDT",
                 "XLMUSDT", "XTZUSDT", "ATOMUSDT", "FILUSDT", "UNIUSDT", "AAVEUSDT", "SUSHIUSDT", "ALGOUSDT",
                 "VETUSDT", "THETAUSDT", "ICPUSDT", "NEARUSDT", "SHIBUSDT", "OPUSDT", "ARBUSDT", "SUIUSDT",
                 "APTUSDT", "PEPEUSDT", "ZECUSDT", "DASHUSDT", "NEOUSDT", "IOTAUSDT"]
FEE_TREND, FEE_ARB = 0.001, 0.0006
OUT = Path(__file__).resolve().parent / "ket_qua_hoi_dong"


def fmt(tbl):
    pct = ["Lợi nhuận lũy kế", "CAGR", "Biến động năm", "Drawdown lớn nhất", "Tháng có lãi"]
    t = tbl.copy()
    for c in t.columns:
        t[c] = t[c].map(lambda v, c=c: f"{v:.1%}" if c in pct else f"{v:.2f}")
    return t.to_string()


def main():
    OUT.mkdir(exist_ok=True)
    cands = UNIVERSE + DEAD_OR_FADED
    print(f"Tải giá spot {len(cands)} coin (gồm {len(DEAD_OR_FADED)} coin đã chết hoặc tụt hạng)...")
    close, qvol = data.load_spot_universe(cands, START, END)
    print("Tải perp và funding BTC, ETH...")
    uni = data.load_universe(ARB, START, END)

    elig = cc.point_in_time_universe(qvol, close)
    ever = elig.any()
    print("Coin từng được chọn vào nhóm 12:", ", ".join(s.replace("USDT", "") for s in ever[ever].index))

    first = close.index[200]
    rng = slice(first, None)

    # ---- Quyết định 4: chọn tham số trên dữ liệu trong mẫu ----
    gt = cc.grid_trend(close, elig, first, IS_END, FEE_TREND)
    ga = cc.grid_arb(uni, ARB, first, IS_END, FEE_ARB)
    best_t, best_a = gt.iloc[0], ga.iloc[0]
    print("\nChọn tham số trend trên 2020-2023 (Sharpe trong mẫu):\n", gt.to_string(index=False))
    print("\nChọn ngưỡng arbitrage trên 2020-2023:\n", ga.to_string(index=False))

    # ---- Các danh mục ----
    core = st.core_hold(close, {"BTCUSDT": 0.6, "ETHUSDT": 0.4})
    arb_old = pd.concat({s: st.funding_arbitrage(uni[s], fee=FEE_ARB) for s in ARB}, axis=1).mean(axis=1).reindex(close.index).fillna(0)
    arb_new = pd.concat({s: st.funding_arbitrage(uni[s], fee=FEE_ARB, entry=best_a.entry) for s in ARB}, axis=1).mean(axis=1).reindex(close.index).fillna(0)
    trend_old, _ = st.trend_following(close[UNIVERSE], fee=FEE_TREND)
    trend_pit, _ = st.trend_following(close, fee=FEE_TREND, eligible=elig)
    trend_new, _ = st.trend_following(close, fast=int(best_t.fast), slow=int(best_t.slow), fee=FEE_TREND, eligible=elig)
    core_reg, scale = cc.core_with_regime(core, close["BTCUSDT"])

    old_sleeves = {"core": core.loc[rng], "funding_arb": arb_old.loc[rng], "trend": trend_old.loc[rng]}
    fund_old = st.combine(old_sleeves, FUND_WEIGHTS)

    # Từng quyết định riêng lẻ, để thấy mỗi thay đổi đóng góp gì
    s_bias = {"core": core.loc[rng], "funding_arb": arb_old.loc[rng], "trend": trend_pit.loc[rng]}
    fund_bias = st.combine(s_bias, FUND_WEIGHTS)
    s_reg = {"core": core_reg.loc[rng], "funding_arb": arb_old.loc[rng], "trend": trend_pit.loc[rng]}
    fund_reg = st.combine(s_reg, FUND_WEIGHTS)

    new_sleeves = {"core": core_reg.loc[rng], "funding_arb": arb_new.loc[rng], "trend": trend_new.loc[rng]}
    w_dyn = cc.risk_budget_weights(new_sleeves)
    fund_new = cc.combine_dynamic(new_sleeves, w_dyn)
    btc = close["BTCUSDT"].pct_change(fill_method=None).loc[rng]

    results = {
        "A. Quỹ cũ (35/35/25)": fund_old,
        "B. + bỏ thiên lệch người sống sót": fund_bias,
        "C. + bộ lọc SMA200 cho Core": fund_reg,
        "D. Quỹ hội đồng (đủ 4 quyết định)": fund_new,
        "Mua và giữ BTC": btc,
    }
    print(f"\n===== TOÀN GIAI ĐOẠN {first.date()} đến {close.index[-1].date()} =====\n")
    full = metrics.table(results); print(fmt(full)); full.to_csv(OUT / "chi_so_toan_giai_doan.csv", encoding="utf-8-sig")
    print(f"\n===== NGOÀI MẪU {OOS_START} đến {close.index[-1].date()} (tham số không được chọn trên đoạn này) =====\n")
    oos = metrics.table({k: v.loc[OOS_START:] for k, v in results.items()}); print(fmt(oos))
    oos.to_csv(OUT / "chi_so_ngoai_mau.csv", encoding="utf-8-sig")

    print("\nTrend-following riêng: ảnh hưởng của thiên lệch người sống sót")
    print(fmt(metrics.table({"12 coin lớn hiện nay (cũ)": trend_old.loc[rng],
                              "Chọn theo khối lượng quá khứ, có coin chết": trend_pit.loc[rng],
                              f"Như trên + tham số {int(best_t.fast)}/{int(best_t.slow)}": trend_new.loc[rng]})))

    print("\nPhần rủi ro của quỹ theo danh mục:")
    rs = pd.DataFrame({"Quỹ cũ": cc.risk_share(old_sleeves, FUND_WEIGHTS),
                       "Quỹ hội đồng": cc.risk_share(new_sleeves, w_dyn)})
    print(rs.map(lambda v: f"{v:.0%}").to_string())
    print("\nTỷ trọng vốn trung bình của quỹ hội đồng:", ", ".join(f"{k} {v:.0%}" for k, v in w_dyn.loc[rng].mean().items()))
    print(f"Số ngày Core bị giảm do BTC dưới SMA200: {(scale.loc[rng] < 1).mean():.0%}")

    yearly = pd.DataFrame({k: (1 + v).groupby(v.index.year).prod() - 1 for k, v in results.items()})
    print("\nLợi nhuận theo năm:\n"); print(yearly.map(lambda v: f"{v:.1%}").to_string())
    yearly.to_csv(OUT / "theo_nam.csv", encoding="utf-8-sig")

    eq = pd.DataFrame({k: metrics.equity(v) for k, v in results.items()})
    fig, ax = plt.subplots(2, 1, figsize=(12, 8), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    col = {"A. Quỹ cũ (35/35/25)": "#9AA0A8", "D. Quỹ hội đồng (đủ 4 quyết định)": "#FF5A1F", "Mua và giữ BTC": "#2B6CB0"}
    for k in ["Mua và giữ BTC", "A. Quỹ cũ (35/35/25)", "D. Quỹ hội đồng (đủ 4 quyết định)"]:
        ax[0].plot(eq.index, eq[k], label=k, color=col[k], lw=2.4 if k.startswith("D") else 1.4)
        e = eq[k]; ax[1].plot(e.index, e / e.cummax() - 1, color=col[k], lw=1.2)
    ax[0].axvline(pd.Timestamp(OOS_START), color="#555", ls="--", lw=1)
    ax[0].text(pd.Timestamp(OOS_START), ax[0].get_ylim()[1] * 0.7, "  ngoài mẫu", color="#555")
    ax[0].set_yscale("log"); ax[0].legend(frameon=False); ax[0].set_ylabel("Giá trị 1 USD (log)")
    ax[0].set_title("Quỹ theo quyết định hội đồng so với quỹ cũ và BTC")
    ax[1].set_ylabel("Drawdown")
    for a in ax:
        a.spines[["top", "right"]].set_visible(False); a.grid(alpha=0.2)
    fig.tight_layout(); fig.savefig(OUT / "so_sanh.png", dpi=150)
    print(f"\nĐã lưu vào {OUT}")


if __name__ == "__main__":
    main()
