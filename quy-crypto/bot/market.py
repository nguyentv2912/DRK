"""Dữ liệu thị trường cho bot (chỉ dùng dữ liệu công khai của Binance).

- Giá spot ngày và khối lượng: data-api.binance.vision (chỉ lấy nến ngày đã đóng).
- Giá hợp đồng vĩnh cửu ngày: file tháng + file ngày trên data.binance.vision (trễ 1–2 ngày).
- Funding: file tháng thật; những ngày chưa có file tháng thì ƯỚC TÍNH từ chỉ số premium theo giờ,
  theo công thức của Binance: F = P + clamp(0,01% − P, −0,05%, +0,05%) cho mỗi kỳ 8 giờ.
"""
from __future__ import annotations

import io
import json
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtest"))
import data as hist  # noqa: E402

CACHE = Path(__file__).resolve().parent / "data_cache"
SPOT_API = "https://data-api.binance.vision/api/v3/klines"
UM = "https://data.binance.vision/data/futures/um"


def _get(url: str) -> bytes | None:
    for i in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
            time.sleep(2 ** i)
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 ** i)
    raise RuntimeError(f"Không tải được {url}")


def _zip_csv(raw: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        df = pd.read_csv(z.open(z.namelist()[0]), header=None)
    if not str(df.iloc[0, 0]).isdigit():
        df = df.iloc[1:]
    return df


def _ms(col: pd.Series) -> pd.DatetimeIndex:
    ts = col.astype("int64")
    ts = ts.where(ts < 10**14, ts // 1000)
    return pd.to_datetime(ts, unit="ms")


def spot(symbols: list[str], days: int = 700) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Giá đóng cửa và khối lượng USDT spot của các nến ngày đã đóng."""
    now_ms = int(time.time() * 1000)
    start = now_ms - days * 86_400_000
    close, qvol = {}, {}
    for s in symbols:
        rows, t0 = [], start
        while True:
            raw = _get(f"{SPOT_API}?symbol={s}&interval=1d&startTime={t0}&limit=1000")
            batch = json.loads(raw) if raw else []
            batch = [b for b in batch if b[6] < now_ms]  # bỏ nến chưa đóng
            if not batch:
                break
            rows += batch
            t0 = batch[-1][0] + 86_400_000
            if len(batch) < 999:
                break
        if not rows:
            continue
        idx = pd.to_datetime([r[0] for r in rows], unit="ms")
        close[s] = pd.Series([float(r[4]) for r in rows], index=idx)
        qvol[s] = pd.Series([float(r[7]) for r in rows], index=idx)
    c, q = pd.DataFrame(close), pd.DataFrame(qvol)
    full = pd.date_range(c.index.min(), c.index.max(), freq="D")
    return c.reindex(full), q.reindex(full)


def _daily_file(kind: str, sym: str, day: pd.Timestamp) -> pd.DataFrame | None:
    d = day.strftime("%Y-%m-%d")
    if kind == "klines":
        name, url = f"{sym}-1d-{d}", f"{UM}/daily/klines/{sym}/1d/{sym}-1d-{d}.zip"
    else:
        name, url = f"{sym}-prem1h-{d}", f"{UM}/daily/premiumIndexKlines/{sym}/1h/{sym}-1h-{d}.zip"
    local = CACHE / "daily" / f"{name}.zip"
    if local.exists():
        raw = local.read_bytes()
    else:
        raw = _get(url)
        if raw is None:
            return None  # chưa phát hành (thường trễ 1–2 ngày)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(raw)
    return _zip_csv(raw)


def _month_start(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.normalize().replace(day=1)


def perp_and_funding(sym: str, start: str, end: pd.Timestamp) -> pd.DataFrame:
    """Giá perp đóng cửa và tổng funding mỗi ngày. Cột funding_uoc_tinh = True nếu funding là số ước tính."""
    end = end.normalize()
    perp = hist.perp_daily(sym, start, end.strftime("%Y-%m-%d"))
    fund = hist.funding_daily(sym, start, end.strftime("%Y-%m-%d"))
    est = pd.Series(False, index=fund.index)
    # Ngày sau file tháng cuối cùng: dùng file ngày
    day = (perp.index.max() + pd.Timedelta(days=1)) if len(perp) else pd.Timestamp(start)
    extra_px = {}
    while day <= end:
        df = _daily_file("klines", sym, day)
        if df is None:
            break
        extra_px[day] = float(df.iloc[0, 4])
        day += pd.Timedelta(days=1)
    perp = pd.concat([perp, pd.Series(extra_px, dtype=float)]).sort_index()
    # Funding ước tính từ premium theo giờ cho các ngày chưa có file tháng
    fday = (fund.index.max() + pd.Timedelta(days=1)) if len(fund) else pd.Timestamp(start)
    prem = []
    d = fday - pd.Timedelta(days=1)
    while d <= end:
        df = _daily_file("premium", sym, d)
        if df is None:
            break
        prem.append(pd.Series(df[4].astype(float).values, index=_ms(df[0])))
        d += pd.Timedelta(days=1)
    if prem:
        p = pd.concat(prem).sort_index()
        p = p[~p.index.duplicated()]
        # Kỳ funding lúc t dùng premium trung bình của 8 giờ trước đó
        win = p.resample("8h", label="right", closed="left").mean().dropna()
        # Nhãn bên phải: kỳ [16:00, 24:00) mang nhãn 00:00 ngày hôm sau, đúng ngày Binance thanh toán funding
        f8 = win + np.clip(0.0001 - win, -0.0005, 0.0005)
        fd = f8.groupby(f8.index.normalize()).sum()
        counts = f8.groupby(f8.index.normalize()).size()
        fd = fd[counts == 3]  # chỉ lấy ngày có đủ 3 kỳ
        fd = fd[fd.index >= fday]
        fund = pd.concat([fund, fd]).sort_index()
        est = pd.concat([est, pd.Series(True, index=fd.index)]).sort_index()
    out = pd.DataFrame({"perp": perp, "funding": fund, "funding_uoc_tinh": est})
    return out[~out.index.duplicated()]
