import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import engine  # noqa: E402

CFG = {
    "von_ban_dau_vnd": 260_000_000, "ty_gia_usdt_vnd": 26000,
    "phan_bo": {"arbitrage": 0.4, "du_phong": 0.05, "core_va_trend": 0.55,
                "core_toi_da_khi_btc_tren_sma200": 0.35, "core_toi_da_khi_btc_duoi_sma200": 0.15},
    "core": {"ty_trong": {"BTCUSDT": 0.6, "ETHUSDT": 0.4}, "mua_dan_so_thang": 12, "mua_gap_doi_khi_btc_duoi": 0},
    "trend": {"sma_nhanh": 20, "sma_cham": 50, "so_coin": 2, "muc_tieu_bien_dong": 0.4, "ty_trong_toi_da_moi_coin": 0.5},
    "arbitrage": {"coin": ["BTCUSDT"], "nguong_funding_trung_binh_7_ngay": 0.0, "don_bay": 1.0},
    "phi": {"spot": 0.0, "perp": 0.0},
    "nguong_giao_dich": {"lech_toi_thieu_trong_danh_muc": 0.0, "lech_toi_thieu_arbitrage": 0.0, "lenh_nho_nhat_usdt": 0},
    "rui_ro": {"sut_giam_giam_mot_nua": 0.1, "sut_giam_dung_giao_dich": 0.2},
}


def _market(n=400, seed=1, flat=False):
    idx = pd.date_range("2025-01-01", periods=n, freq="D")
    rng = np.random.default_rng(seed)
    r = np.zeros((n, 2)) if flat else rng.normal(0.001, 0.03, (n, 2))
    close = pd.DataFrame(100 * np.exp(np.cumsum(r, axis=0)), index=idx, columns=["BTCUSDT", "ETHUSDT"])
    qvol = pd.DataFrame(1e6, index=idx, columns=close.columns)
    arb = {"BTCUSDT": pd.DataFrame({"perp": close["BTCUSDT"], "funding": 0.0003, "funding_uoc_tinh": False})}
    return close, qvol, arb


def test_nav_unchanged_with_flat_prices_no_fees_no_funding():
    close, qvol, arb = _market(flat=True)
    arb["BTCUSDT"]["funding"] = 0.0
    sig = engine.build_signals(close, qvol, arb, CFG)
    st = engine.new_state(CFG, "2025-11-01")
    for d in pd.date_range("2025-11-01", close.index[-1]):
        engine.step(st, sig, d, CFG)
    assert abs(st["nav"][-1]["nav_usdt"] - 10_000) < 1e-6


def test_arbitrage_earns_funding_when_prices_flat():
    close, qvol, arb = _market(flat=True)
    sig = engine.build_signals(close, qvol, arb, CFG)
    st = engine.new_state(CFG, "2025-11-01")
    days = pd.date_range("2025-11-01", "2025-11-30")
    for d in days:
        engine.step(st, sig, d, CFG)
    # 40% vốn vào túi arb, 1/2 làm chân spot/short => funding trên 20% vốn mỗi ngày (trừ ngày mở lệnh).
    # Vị thế lớn dần theo tiền funding thu được (lãi kép) nên cho sai số 1%.
    expected = 10_000 * 0.4 * 0.5 * 0.0003 * (len(days) - 1)
    assert abs((st["nav"][-1]["nav_usdt"] - 10_000) / expected - 1) < 0.01


def test_signals_do_not_use_future_prices():
    close, qvol, arb = _market()
    d = close.index[300]
    s1 = engine.build_signals(close, qvol, arb, CFG)
    c2 = close.copy(); c2.loc[d + pd.Timedelta(days=1):] *= 3
    s2 = engine.build_signals(c2, qvol, arb, CFG)
    pd.testing.assert_series_equal(s1.trend_w.loc[d], s2.trend_w.loc[d])
    assert s1.regime_on.loc[d] == s2.regime_on.loc[d]
    assert abs(s1.core_share.loc[d] - s2.core_share.loc[d]) < 1e-12
