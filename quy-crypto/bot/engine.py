"""Bộ máy bot chạy thử: tính tín hiệu, khớp lệnh giả lập, giữ sổ sách.

Mọi chỉ báo đều chỉ dùng dữ liệu đến hết ngày đang xét (đường trung bình, biến động, chọn coin theo khối lượng
quá khứ). Bot quyết định tại giá đóng cửa ngày D và nắm giữ sang ngày D+1, giống backtest.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtest"))
import council as cc  # noqa: E402
import strategies as st  # noqa: E402


@dataclass
class Signals:
    close: pd.DataFrame          # giá spot đóng cửa
    close_ff: pd.DataFrame       # giá dùng để định giá và khớp lệnh (điền giá gần nhất nếu thiếu)
    trend_w: pd.DataFrame        # trọng số trend mục tiêu tại ngày D (chưa nhân rủi ro)
    regime_on: pd.Series         # True nếu BTC trên SMA200 tại ngày D
    core_share: pd.Series        # phần của Core trong 55% theo ngân sách rủi ro (dùng dữ liệu đến D)
    perp: pd.DataFrame           # giá perp
    funding: pd.DataFrame        # funding ngày
    funding_est: pd.DataFrame    # True nếu funding là ước tính
    arb_on: pd.DataFrame         # True nếu trung bình funding 7 ngày > ngưỡng
    eligible: pd.DataFrame       # 12 coin được chọn


def build_signals(close, qvol, arb_data: dict, cfg) -> Signals:
    t, c, a = cfg["trend"], cfg["core"], cfg["arbitrage"]
    elig = cc.point_in_time_universe(qvol, close, top=t["so_coin"])
    _, w = st.trend_following(close, fast=t["sma_nhanh"], slow=t["sma_cham"], target_vol=t["muc_tieu_bien_dong"],
                              max_weight=t["ty_trong_toi_da_moi_coin"], eligible=elig, lag=0)
    btc = close["BTCUSDT"]
    regime = (btc > btc.rolling(200).mean()).fillna(False)
    # Ngân sách rủi ro: lợi nhuận lịch sử của Core và Trend (bản backtest, có độ trễ chuẩn)
    core_ret = st.core_hold(close, c["ty_trong"])
    trend_ret, _ = st.trend_following(close, fast=t["sma_nhanh"], slow=t["sma_cham"], target_vol=t["muc_tieu_bien_dong"],
                                      max_weight=t["ty_trong_toi_da_moi_coin"], eligible=elig)
    vol = pd.DataFrame({"core": core_ret.rolling(90, min_periods=30).std(),
                        "trend": trend_ret.rolling(90, min_periods=30).std()})
    inv = 1 / vol.replace(0, np.nan)
    share = (inv["core"] / inv.sum(axis=1)).fillna(0.5)
    perp = pd.DataFrame({s: d["perp"] for s, d in arb_data.items()}).reindex(close.index)
    fund = pd.DataFrame({s: d["funding"] for s, d in arb_data.items()}).reindex(close.index)
    fest = pd.DataFrame({s: d["funding_uoc_tinh"] for s, d in arb_data.items()}).reindex(close.index).fillna(False)
    arb_on = fund.rolling(7).mean() > a["nguong_funding_trung_binh_7_ngay"]
    return Signals(close, close.ffill(), w, regime, share, perp, fund, fest, arb_on, elig)


def new_state(cfg, start: str) -> dict:
    usd = cfg["von_ban_dau_vnd"] / cfg["ty_gia_usdt_vnd"]
    return {
        "bat_dau": start, "ngay_cuoi": None, "von_usdt": usd,
        "tui": {"core": {"cash": 0.0, "pos": {}}, "trend": {"cash": 0.0, "pos": {}},
                "arb": {"cash": 0.0, "spot": {}, "short": {}, "perp_px": {}}, "du_phong": {"cash": usd}},
        "core_dot_mua": 0, "thang_cuoi": None, "regime_cuoi": None,
        "dinh_nav": usd, "dung_giao_dich": False, "nav": [], "lenh": [],
    }


def _value(tui, px) -> float:
    v = tui["cash"]
    for s, q in tui.get("pos", {}).items():
        v += q * px[s]
    for s, q in tui.get("spot", {}).items():
        v += q * px[s]
    return v


def nav_parts(state, px) -> dict:
    return {k: _value(v, px) for k, v in state["tui"].items()}


def _trade(state, tui_name, book, sym, dq, price, fee, day, note):
    """Mua (dq>0) hoặc bán (dq<0) dq đơn vị, trừ phí vào tiền của túi."""
    tui = state["tui"][tui_name]
    notional = dq * price
    tui["cash"] -= notional + abs(notional) * fee
    tui[book][sym] = tui[book].get(sym, 0.0) + dq
    if abs(tui[book][sym]) < 1e-12:
        del tui[book][sym]
    state["lenh"].append({"ngay": day, "tui": tui_name, "loai": book, "coin": sym,
                          "so_luong": round(dq, 8), "gia": round(price, 6), "gia_tri_usdt": round(notional, 2),
                          "phi_usdt": round(abs(notional) * fee, 4), "ly_do": note})


def step(state, sig: Signals, day: pd.Timestamp, cfg) -> dict:
    """Xử lý một ngày. Trả về thông tin để báo cáo."""
    px = sig.close_ff.loc[day]
    fee_s, fee_p = cfg["phi"]["spot"], cfg["phi"]["perp"]
    band, band_arb, min_tr = (cfg["nguong_giao_dich"][k] for k in ("lech_toi_thieu_trong_danh_muc", "lech_toi_thieu_arbitrage", "lenh_nho_nhat_usdt"))
    dstr = day.strftime("%Y-%m-%d")
    arb = state["tui"]["arb"]

    # 1. Chân short perp: thanh toán lãi lỗ theo giá và funding của ngày
    for s, q in list(arb["short"].items()):
        cur = float(sig.perp.at[day, s])
        f = float(sig.funding.at[day, s]) if not np.isnan(sig.funding.at[day, s]) else 0.0
        arb["cash"] += q * (arb["perp_px"][s] - cur) + q * cur * f
        arb["perp_px"][s] = cur

    # 2. Quy tắc sụt giảm
    nav = sum(nav_parts(state, px).values())
    state["dinh_nav"] = max(state["dinh_nav"], nav)
    dd = nav / state["dinh_nav"] - 1
    if dd <= -cfg["rui_ro"]["sut_giam_dung_giao_dich"]:
        state["dung_giao_dich"] = True
    risk_scale = 0.5 if dd <= -cfg["rui_ro"]["sut_giam_giam_mot_nua"] else 1.0
    halted = state["dung_giao_dich"]

    # 3. Đầu tháng hoặc khi BTC cắt đường 200 ngày: chia lại vốn giữa các túi
    regime = bool(sig.regime_on.loc[day])
    month = dstr[:7]
    pb = cfg["phan_bo"]
    cap = pb["core_toi_da_khi_btc_tren_sma200"] if regime else pb["core_toi_da_khi_btc_duoi_sma200"]
    w_core = min(cap, pb["core_va_trend"] * float(sig.core_share.loc[day]))
    weights = {"core": w_core, "trend": pb["core_va_trend"] - w_core, "arb": pb["arbitrage"], "du_phong": pb["du_phong"]}
    realloc = month != state["thang_cuoi"] or regime != state["regime_cuoi"]
    if month != state["thang_cuoi"]:
        state["core_dot_mua"] = min(cfg["core"]["mua_dan_so_thang"],
                                    state["core_dot_mua"] + (2 if px["BTCUSDT"] < cfg["core"]["mua_gap_doi_khi_btc_duoi"] else 1))
    if realloc:
        parts = nav_parts(state, px)
        for k, wk in weights.items():
            state["tui"][k]["cash"] += nav * wk - parts[k]
    state["thang_cuoi"], state["regime_cuoi"] = month, regime

    # 4. Core: giải ngân dần, BTC/ETH theo tỷ trọng cố định
    core = state["tui"]["core"]
    sv = _value(core, px)
    invested = 0.0 if halted else min(1.0, state["core_dot_mua"] / cfg["core"]["mua_dan_so_thang"]) * risk_scale
    for s, w in cfg["core"]["ty_trong"].items():
        tgt = sv * invested * w
        cur = core["pos"].get(s, 0.0) * px[s]
        if abs(tgt - cur) > max(band * sv, min_tr) or (tgt == 0 and cur > 0):
            _trade(state, "core", "pos", s, (tgt - cur) / px[s], px[s], fee_s, dstr, "Core: mua dần / tái cân bằng")

    # 5. Trend: bán trước, mua sau
    tr = state["tui"]["trend"]
    sv = _value(tr, px)
    wrow = sig.trend_w.loc[day].fillna(0.0) * (0.0 if halted else risk_scale)
    orders = []
    for s in set(wrow[wrow > 0].index) | set(tr["pos"]):
        tgt = sv * float(wrow.get(s, 0.0))
        cur = tr["pos"].get(s, 0.0) * px[s]
        if abs(tgt - cur) > max(band * sv, min_tr) or (tgt == 0 and cur > 0):
            orders.append((tgt - cur, s))
    for diff, s in sorted(orders):
        _trade(state, "trend", "pos", s, diff / px[s], px[s], fee_s, dstr,
               "Trend: có xu hướng tăng" if diff > 0 else "Trend: hết xu hướng / giảm tỷ trọng")

    # 6. Arbitrage: mua spot + bán khống perp cùng giá trị
    sv = _value(arb, px)
    syms = cfg["arbitrage"]["coin"]
    for s in syms:
        on = bool(sig.arb_on.at[day, s]) if not pd.isna(sig.arb_on.at[day, s]) else False
        tgt = sv / len(syms) / 2 * cfg["arbitrage"]["don_bay"] if on else 0.0
        cur = arb["spot"].get(s, 0.0) * px[s]
        if (tgt == 0 and cur > 0) or (tgt > 0 and abs(tgt - cur) > band_arb * tgt):
            pp = float(sig.perp.at[day, s])
            dq = (tgt - cur) / px[s]
            _trade(state, "arb", "spot", s, dq, px[s], fee_s, dstr, "Arbitrage: " + ("mở/điều chỉnh" if on else "đóng, funding âm"))
            arb["short"][s] = arb["short"].get(s, 0.0) + dq
            arb["cash"] -= abs(dq * pp) * fee_p
            arb["perp_px"][s] = pp
            if abs(arb["short"][s]) < 1e-12:
                del arb["short"][s]
                arb["perp_px"].pop(s, None)

    parts = nav_parts(state, px)
    nav = sum(parts.values())
    state["ngay_cuoi"] = dstr
    row = {"ngay": dstr, "nav_usdt": round(nav, 2), **{f"tui_{k}": round(v, 2) for k, v in parts.items()},
           "btc": float(px["BTCUSDT"]), "btc_tren_sma200": regime, "sut_giam": round(nav / state["dinh_nav"] - 1, 4)}
    state["nav"].append(row)
    return {"weights": weights, "risk_scale": risk_scale, "halted": halted, "dd": dd, "regime": regime}
