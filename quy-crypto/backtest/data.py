"""Tải và lưu cache dữ liệu công khai của Binance.

- Giá spot ngày: data-api.binance.vision (REST klines)
- Giá hợp đồng vĩnh cửu (USDT-M) ngày và lịch sử funding rate: file zip tháng tại data.binance.vision
"""
from __future__ import annotations

import io
import json
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

CACHE = Path(__file__).resolve().parent / "data_cache"
SPOT_API = "https://data-api.binance.vision/api/v3/klines"
VISION = "https://data.binance.vision/data/futures/um/monthly"


def _get(url: str, retries: int = 4) -> bytes | None:
    for i in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            time.sleep(2 ** i)
        except (urllib.error.URLError, TimeoutError):
            time.sleep(2 ** i)
    raise RuntimeError(f"Không tải được {url}")


def _months(start: str, end: str):
    p = pd.period_range(start=start, end=end, freq="M")
    return [f"{x.year}-{x.month:02d}" for x in p]


def spot_daily(symbol: str, start: str, end: str) -> pd.Series:
    """Giá đóng cửa spot theo ngày (UTC), index là ngày."""
    f = CACHE / f"spot_{symbol}_{start}_{end}.csv"
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True)["close"]
    t0 = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp() * 1000)
    t1 = int(datetime.fromisoformat(end).replace(tzinfo=timezone.utc).timestamp() * 1000)
    rows = []
    while t0 < t1:
        raw = _get(f"{SPOT_API}?symbol={symbol}&interval=1d&startTime={t0}&endTime={t1}&limit=1000")
        batch = json.loads(raw) if raw else []
        if not batch:
            break
        rows += batch
        t0 = batch[-1][0] + 86_400_000
    s = pd.Series(
        [float(r[4]) for r in rows],
        index=pd.to_datetime([r[0] for r in rows], unit="ms").normalize(),
        name="close",
    )
    s = s[~s.index.duplicated()]
    CACHE.mkdir(exist_ok=True)
    s.to_frame().to_csv(f)
    return s


def _vision_monthly(kind: str, symbol: str, start: str, end: str) -> pd.DataFrame:
    frames = []
    for m in _months(start, end):
        if kind == "klines":
            name = f"{symbol}-1d-{m}"
            url = f"{VISION}/klines/{symbol}/1d/{name}.zip"
        else:
            name = f"{symbol}-fundingRate-{m}"
            url = f"{VISION}/fundingRate/{symbol}/{name}.zip"
        local = CACHE / "vision" / f"{name}.zip"
        if local.exists():
            raw = local.read_bytes()
        else:
            raw = _get(url)
            if raw is None:  # tháng chưa có dữ liệu (coin chưa niêm yết hoặc tháng chưa kết thúc)
                continue
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            with z.open(z.namelist()[0]) as fh:
                df = pd.read_csv(fh, header=None)
        # Một số file có dòng tiêu đề, một số không
        if not str(df.iloc[0, 0]).replace(".", "").isdigit():
            df = df.iloc[1:]
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def perp_daily(symbol: str, start: str, end: str) -> pd.Series:
    df = _vision_monthly("klines", symbol, start, end)
    if df.empty:
        return pd.Series(dtype=float, name="close")
    s = pd.Series(
        df[4].astype(float).values,
        index=pd.to_datetime(df[0].astype("int64"), unit="ms").dt.normalize(),
        name="close",
    )
    return s[~s.index.duplicated()].sort_index()


def funding_daily(symbol: str, start: str, end: str) -> pd.Series:
    """Tổng funding rate trong ngày (thường 3 kỳ 8 giờ). Dương = phe short nhận tiền."""
    df = _vision_monthly("funding", symbol, start, end)
    if df.empty:
        return pd.Series(dtype=float, name="funding")
    ts = pd.to_datetime(df[0].astype("int64"), unit="ms")
    s = pd.Series(df[2].astype(float).values, index=ts)
    return s.groupby(s.index.normalize()).sum().rename("funding")


def load_universe(symbols: list[str], start: str, end: str) -> dict[str, pd.DataFrame]:
    """Trả về {symbol: DataFrame[spot, perp, funding]} theo ngày."""
    out = {}
    for sym in symbols:
        spot = spot_daily(sym, start, end)
        perp = perp_daily(sym, start, end)
        fund = funding_daily(sym, start, end)
        df = pd.concat({"spot": spot, "perp": perp, "funding": fund}, axis=1).sort_index()
        df = df.loc[start:end]
        out[sym] = df
        print(f"  {sym}: spot {spot.notna().sum()} ngày, perp {perp.notna().sum()} ngày, funding {fund.notna().sum()} ngày")
    return out


SPOT_VISION = "https://data.binance.vision/data/spot/monthly/klines"


def _spot_month(symbol: str, m: str) -> pd.DataFrame | None:
    name = f"{symbol}-1d-{m}"
    local = CACHE / "vision_spot" / f"{name}.zip"
    if local.exists():
        raw = local.read_bytes()
        if not raw:
            return None
    else:
        raw = _get(f"{SPOT_VISION}/{symbol}/1d/{name}.zip")
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(raw or b"")  # file rỗng = tháng không có dữ liệu
        if raw is None:
            return None
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        with z.open(z.namelist()[0]) as fh:
            df = pd.read_csv(fh, header=None)
    if not str(df.iloc[0, 0]).isdigit():
        df = df.iloc[1:]
    return df


def spot_vision(symbol: str, start: str, end: str) -> pd.DataFrame:
    """Giá đóng cửa và khối lượng USDT spot theo ngày, kể cả coin đã bị hủy niêm yết.

    Từ 2025 Binance ghi thời gian bằng micro giây; hàm tự đổi về mili giây.
    """
    frames = [f for f in (_spot_month(symbol, m) for m in _months(start, end)) if f is not None]
    if not frames:
        return pd.DataFrame(columns=["close", "qvol"])
    df = pd.concat(frames, ignore_index=True)
    ts = df[0].astype("int64")
    ts = ts.where(ts < 10**14, ts // 1000)
    out = pd.DataFrame(
        {"close": df[4].astype(float).values, "qvol": df[7].astype(float).values},
        index=pd.to_datetime(ts, unit="ms").dt.normalize(),
    )
    return out[~out.index.duplicated()].sort_index()


def load_spot_universe(symbols: list[str], start: str, end: str, workers: int = 16):
    """Tải song song. Trả về (giá đóng cửa, khối lượng USDT), mỗi cái là DataFrame ngày x coin.

    Ngày coin không giao dịch để trống (không điền giá cũ), nên lợi nhuận qua khoảng trống là NaN.
    Ví dụ LUNA: ngừng giao dịch 5/2022, sau đó mã LUNAUSDT được dùng cho đồng LUNA mới.
    """
    from concurrent.futures import ThreadPoolExecutor

    jobs = [(s, m) for s in symbols for m in _months(start, end)]
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(lambda j: _spot_month(*j), jobs))
    full = pd.date_range(start, end, freq="D")
    close, qvol = {}, {}
    for s in symbols:
        d = spot_vision(s, start, end)
        close[s] = d["close"].reindex(full)
        qvol[s] = d["qvol"].reindex(full)
    return pd.DataFrame(close), pd.DataFrame(qvol)
