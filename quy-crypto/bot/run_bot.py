"""Bot chạy thử (paper trading) cho quỹ: KHÔNG đặt lệnh thật, chỉ mô phỏng bằng giá thật.

Cách dùng:
    python run_bot.py chay                      # chạy tiếp từ ngày đã xử lý đến ngày có dữ liệu mới nhất
    python run_bot.py chay-lui --tu 2026-06-01  # chạy lùi từ một ngày trong quá khứ để xem bot hành xử ra sao

Sổ sách lưu trong state/ (chạy thật) hoặc state_chay_lui/ (chạy lùi): trang_thai.json, nav.csv, lenh.csv,
và báo cáo hằng ngày trong bao_cao/.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

import engine
import market

HERE = Path(__file__).resolve().parent


def vnd(x: float, rate: float) -> str:
    return f"{x * rate:,.0f}".replace(",", ".") + " đ"


def num(x: float, d: int = 0) -> str:
    """Số kiểu Việt Nam: dấu chấm phân cách hàng nghìn, dấu phẩy thập phân."""
    return f"{x:,.{d}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def pct(x: float, d: int = 2, sign: bool = False) -> str:
    return (f"{x * 100:+.{d}f}" if sign else f"{x * 100:.{d}f}").replace(".", ",") + "%"


def load_signals(cfg):
    print("Tải giá spot...")
    close, qvol = market.spot(cfg["ung_vien_coin"])
    print("Tải giá perp và funding...")
    arb = {s: market.perp_and_funding(s, "2025-01-01", close.index.max()) for s in cfg["arbitrage"]["coin"]}
    sig = engine.build_signals(close, qvol, arb, cfg)
    last = min(close["BTCUSDT"].last_valid_index(),
               *[sig.perp[s].last_valid_index() for s in cfg["arbitrage"]["coin"]],
               *[sig.funding[s].last_valid_index() for s in cfg["arbitrage"]["coin"]])
    return sig, last


def report(state, sig, day, info, cfg) -> str:
    r = cfg["ty_gia_usdt_vnd"]
    px = sig.close_ff.loc[day]
    nav = state["nav"][-1]["nav_usdt"]
    start_usd = state["von_usdt"]
    first = pd.Timestamp(state["bat_dau"])
    btc0 = sig.close_ff.at[first, "BTCUSDT"]
    hold = start_usd * px["BTCUSDT"] / btc0
    sma = sig.close["BTCUSDT"].rolling(200).mean().loc[day]
    parts = engine.nav_parts(state, px)
    L = [f"# Báo cáo bot chạy thử – ngày {day:%d/%m/%Y}", "",
         "> Mô phỏng bằng giá thật của Binance. Không có lệnh thật nào được đặt.", "",
         "## Tổng quan", "",
         "| | Giá trị |", "|---|---|",
         f"| Tài sản hiện tại | **{vnd(nav, r)}** ({num(nav)} USDT) |",
         f"| Lãi/lỗ từ {first:%d/%m/%Y} | {vnd(nav - start_usd, r)} ({pct(nav / start_usd - 1, sign=True)}) |",
         f"| Nếu chỉ giữ BTC cùng số vốn | {vnd(hold, r)} ({pct(hold / start_usd - 1, sign=True)}) |",
         f"| Sụt giảm từ đỉnh | {pct(info['dd'])} |", "",
         "## Trạng thái quy tắc", "",
         f"- BTC {num(px['BTCUSDT'])} USD, đường 200 ngày {num(sma)} USD: **{'TRÊN' if info['regime'] else 'DƯỚI'} đường 200 ngày** → Core tối đa "
         f"{pct(cfg['phan_bo']['core_toi_da_khi_btc_tren_sma200' if info['regime'] else 'core_toi_da_khi_btc_duoi_sma200'], 0)}.",
         f"- Core đã giải ngân {state['core_dot_mua']}/{cfg['core']['mua_dan_so_thang']} đợt.",
         f"- Hệ số rủi ro: {pct(info['risk_scale'], 0)}" + (" (đã giảm một nửa vì sụt giảm quá 10%)" if info["risk_scale"] < 1 else "") + ".",
         "- **ĐANG DỪNG GIAO DỊCH** vì sụt giảm quá 20%: cần họp rà soát." if info["halted"] else "- Không có quy tắc dừng giao dịch nào bị kích hoạt.", "",
         "## Phân bổ", "", "| Túi | Mục tiêu | Hiện tại | % tài sản |", "|---|---|---|---|"]
    names = {"core": "Core BTC/ETH", "trend": "Trend-following", "arb": "Arbitrage funding", "du_phong": "Dự phòng"}
    for k in ["core", "trend", "arb", "du_phong"]:
        L.append(f"| {names[k]} | {pct(info['weights'][k], 0)} | {vnd(parts[k], r)} | {pct(parts[k] / nav, 1)} |")
    L += ["", "## Vị thế", ""]
    core = state["tui"]["core"]
    L.append("**Core:** " + (", ".join(f"{s.replace('USDT', '')} {num(q, 6)} ({vnd(q * px[s], r)})" for s, q in core["pos"].items()) or "chưa mua")
             + f"; tiền chờ giải ngân {vnd(core['cash'], r)}.")
    tr = state["tui"]["trend"]
    L.append("**Trend:** " + (", ".join(f"{s.replace('USDT', '')} ({vnd(q * px[s], r)})" for s, q in tr["pos"].items()) or "toàn bộ tiền mặt, chưa coin nào có xu hướng tăng")
             + f"; tiền mặt {vnd(tr['cash'], r)}.")
    arb = state["tui"]["arb"]
    for s in cfg["arbitrage"]["coin"]:
        f7 = sig.funding[s].rolling(7).mean().loc[day]
        est = " (ước tính từ chỉ số premium)" if bool(sig.funding_est.at[day, s]) else ""
        pos = arb["spot"].get(s, 0.0)
        L.append(f"**Arbitrage {s.replace('USDT', '')}:** funding TB 7 ngày {pct(f7, 4)}/ngày (~{pct(f7 * 365, 1)}/năm){est}; "
                 + (f"giữ {num(pos, 6)} spot và bán khống {num(arb['short'].get(s, 0), 6)} perp." if pos else "đang đứng ngoài."))
    today = [x for x in state["lenh"] if x["ngay"] == day.strftime("%Y-%m-%d")]
    L += ["", f"## Lệnh hôm nay ({len(today)})", ""]
    if today:
        L += ["| Túi | Coin | Mua/Bán | Giá trị | Lý do |", "|---|---|---|---|---|"]
        for x in today:
            L.append(f"| {x['tui']} | {x['coin'].replace('USDT', '')}{' (spot)' if x['loai'] == 'spot' else ''} | {'Mua' if x['so_luong'] > 0 else 'Bán'} | "
                     f"{vnd(abs(x['gia_tri_usdt']), r)} | {x['ly_do']} |")
    else:
        L.append("Không có lệnh.")
    L += ["", f"_Tỷ giá giả định {r:,} đ/USDT. Dữ liệu đến hết ngày {day:%d/%m/%Y} (file của Binance thường trễ 1–2 ngày)._".replace(",", ".")]
    return "\n".join(L) + "\n"


def run(folder: Path, start: str | None, fresh: bool):
    cfg = json.loads((HERE / "config.json").read_text())
    sig, last = load_signals(cfg)
    folder.mkdir(exist_ok=True)
    sf = folder / "trang_thai.json"
    if fresh or not sf.exists():
        first = pd.Timestamp(start) if start else last
        state = engine.new_state(cfg, first.strftime("%Y-%m-%d"))
        days = pd.date_range(first, last, freq="D")
    else:
        state = json.loads(sf.read_text())
        days = pd.date_range(pd.Timestamp(state["ngay_cuoi"]) + pd.Timedelta(days=1), last, freq="D")
    if len(days) == 0:
        print(f"Chưa có dữ liệu mới sau {state['ngay_cuoi']}.")
        return
    (folder / "bao_cao").mkdir(exist_ok=True)
    for d in days:
        info = engine.step(state, sig, d, cfg)
        if d == days[-1] or d.day == 1 or len(days) <= 31:
            (folder / "bao_cao" / f"{d:%Y-%m-%d}.md").write_text(report(state, sig, d, info, cfg))
    md = report(state, sig, days[-1], info, cfg)
    (folder / "bao_cao" / "moi_nhat.md").write_text(md)
    sf.write_text(json.dumps(state, ensure_ascii=False, indent=1, default=float))
    pd.DataFrame(state["nav"]).to_csv(folder / "nav.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(state["lenh"]).to_csv(folder / "lenh.csv", index=False, encoding="utf-8-sig")
    print(md)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("lenh", choices=["chay", "chay-lui"])
    ap.add_argument("--tu", help="ngày bắt đầu khi chạy lùi, ví dụ 2026-06-01")
    a = ap.parse_args()
    if a.lenh == "chay":
        run(HERE / "state", None, fresh=False)
    else:
        run(HERE / "state_chay_lui", a.tu or "2026-06-01", fresh=True)
