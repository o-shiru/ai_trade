#!/usr/bin/env python3
"""Fetch OHLC data with source fallback policy.

Flow:
1) Try BingX API (primary)
2) Check history sufficiency by minimum_history_days
3) If insufficient or failed, fallback to Yahoo Finance

Outputs raw CSV files under configured raw_dir.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


@dataclass
class Candle:
    ts: int  # epoch milliseconds
    open: float
    high: float
    low: float
    close: float
    volume: float


def load_config(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def to_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def format_raw_symbol(symbol: str) -> str:
    return symbol.lower().replace("/", "")


def normalize_timeframe_for_yahoo(tf: str) -> str:
    mapping = {
        "1m": "1m",
        "5m": "5m",
        "15m": "15m",
        "30m": "30m",
        "1h": "60m",
        "4h": "1h",
        "1d": "1d",
    }
    if tf not in mapping:
        raise ValueError(f"unsupported timeframe for yahoo: {tf}")
    return mapping[tf]


def yahoo_interval_max_days(interval: str) -> Optional[int]:
    # Yahoo chart API retention constraints for intraday intervals.
    # 60m and below are typically limited to about 60 days per request.
    if interval in {"1m"}:
        return 7
    if interval in {"2m", "5m", "15m", "30m", "60m"}:
        return 60
    return None


def normalize_timeframe_for_bingx(tf: str) -> str:
    mapping = {
        "1m": "1m",
        "5m": "5m",
        "15m": "15m",
        "30m": "30m",
        "1h": "1h",
        "4h": "4h",
        "1d": "1d",
    }
    if tf not in mapping:
        raise ValueError(f"unsupported timeframe for bingx: {tf}")
    return mapping[tf]


def timeframe_to_ms(tf: str) -> int:
    mapping = {
        "1m": 60_000,
        "5m": 5 * 60_000,
        "15m": 15 * 60_000,
        "30m": 30 * 60_000,
        "1h": 60 * 60_000,
        "4h": 4 * 60 * 60_000,
        "1d": 24 * 60 * 60_000,
    }
    if tf not in mapping:
        raise ValueError(f"unsupported timeframe to ms: {tf}")
    return mapping[tf]


def http_get_json(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 20,
    retries: int = 5,
    base_wait: float = 1.2,
) -> dict:
    merged_headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) CodexFetcher/1.0",
        "Accept": "application/json,text/plain,*/*",
    }
    if headers:
        merged_headers.update(headers)

    last_error: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            req = Request(url, headers=merged_headers)
            with urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
            return json.loads(raw)
        except HTTPError as exc:
            last_error = exc
            if exc.code == 429 and attempt < retries:
                sleep_s = base_wait * (2 ** (attempt - 1)) + random.uniform(0, 0.4)
                time.sleep(sleep_s)
                continue
            raise
        except URLError as exc:
            last_error = exc
            if attempt < retries:
                sleep_s = base_wait * (2 ** (attempt - 1)) + random.uniform(0, 0.4)
                time.sleep(sleep_s)
                continue
            raise

    if last_error:
        raise last_error
    raise RuntimeError("failed to fetch URL")


def parse_bingx_candles(payload: dict) -> List[Candle]:
    # Supports common BingX payload variants.
    data = payload.get("data")
    if data is None and payload.get("code") not in (0, "0"):
        raise ValueError(f"bingx response error: {payload}")

    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("klines", "candles", "items"):
            if isinstance(data.get(key), list):
                rows = data[key]
                break

    candles: List[Candle] = []
    for r in rows:
        if isinstance(r, list) and len(r) >= 6:
            ts = int(float(r[0]))
            candles.append(
                Candle(
                    ts=ts,
                    open=float(r[1]),
                    high=float(r[2]),
                    low=float(r[3]),
                    close=float(r[4]),
                    volume=float(r[5]),
                )
            )
        elif isinstance(r, dict):
            ts_val = r.get("time") or r.get("timestamp") or r.get("openTime")
            if ts_val is None:
                continue
            candles.append(
                Candle(
                    ts=int(float(ts_val)),
                    open=float(r["open"]),
                    high=float(r["high"]),
                    low=float(r["low"]),
                    close=float(r["close"]),
                    volume=float(r.get("volume", r.get("vol", 0.0))),
                )
            )

    # Deduplicate and sort ascending.
    dedup = {c.ts: c for c in candles}
    return [dedup[k] for k in sorted(dedup.keys())]


def bingx_symbol_candidates(symbol: str) -> List[str]:
    s = symbol.upper().replace("/", "")
    # Use only NCCOGOLD feed for XAUUSD-equivalent.
    if s == "XAUUSD":
        return ["NCCOGOLD2USD-USDT"]
    return [symbol]


def fetch_bingx(symbol: str, timeframe: str, start_ms: int, end_ms: int, limit: int = 1000) -> Tuple[List[Candle], str]:
    base = os.getenv("BINGX_BASE_URL", "https://open-api.bingx.com")
    endpoint = os.getenv("BINGX_KLINES_ENDPOINT", "/openApi/swap/v3/quote/klines")
    endpoint_candidates = [endpoint, "/openApi/swap/v2/quote/klines", "/openApi/spot/v1/market/kline"]
    api_key = os.getenv("BINGX_API_KEY", "")

    headers = {}
    if api_key:
        headers["X-BX-APIKEY"] = api_key

    interval = normalize_timeframe_for_bingx(timeframe)
    tf_ms = timeframe_to_ms(timeframe)
    # Keep each request range reasonably small, otherwise some symbols return empty.
    chunk_ms = min((limit - 5) * tf_ms, 7 * 24 * 60 * 60 * 1000)
    if chunk_ms <= 0:
        chunk_ms = 3 * 24 * 60 * 60 * 1000

    for bx_symbol in bingx_symbol_candidates(symbol):
        for ep in endpoint_candidates:
            all_rows: Dict[int, Candle] = {}
            try:
                cur = start_ms
                while cur < end_ms:
                    nxt = min(cur + chunk_ms, end_ms)
                    query = urlencode(
                        {
                            "symbol": bx_symbol,
                            "interval": interval,
                            "startTime": cur,
                            "endTime": nxt,
                            "limit": limit,
                        }
                    )
                    url = f"{base}{ep}?{query}"
                    payload = http_get_json(url, headers=headers)
                    candles = parse_bingx_candles(payload)
                    for c in candles:
                        if start_ms <= c.ts <= end_ms:
                            all_rows[c.ts] = c
                    cur = nxt + 1
                    time.sleep(0.06)
                if all_rows:
                    return [all_rows[k] for k in sorted(all_rows.keys())], bx_symbol
            except HTTPError as exc:
                if exc.code == 404:
                    continue
                raise
    return [], ""


def yahoo_symbols(symbol: str) -> List[str]:
    # Example: XAUUSD -> XAUUSD=X
    s = symbol.upper()
    candidates = []
    if s.endswith("=X"):
        candidates.append(s)
    else:
        candidates.append(f"{s}=X")

    # For XAUUSD, Yahoo often has better continuity with GC=F.
    if s == "XAUUSD":
        candidates.append("GC=F")
    return candidates


def fetch_yahoo(symbol: str, timeframe: str, start_ms: int, end_ms: int) -> List[Candle]:
    interval = normalize_timeframe_for_yahoo(timeframe)
    period1 = start_ms // 1000
    period2 = end_ms // 1000
    max_days = yahoo_interval_max_days(interval)
    last_error: Optional[Exception] = None
    for sym in yahoo_symbols(symbol):
        try:
            encoded_sym = quote(sym, safe="")
            merged: Dict[int, Candle] = {}

            ranges: List[Tuple[int, int]] = []
            if max_days is None:
                ranges = [(period1, period2)]
            else:
                # Intraday data is retention-limited on Yahoo.
                # Prioritize most recent window to ensure we at least get usable data.
                chunk = max_days * 24 * 60 * 60
                effective_start = max(period1, period2 - chunk)
                ranges = [(effective_start, period2)]

            for p1, p2 in ranges:
                query = urlencode(
                    {
                        "period1": p1,
                        "period2": p2,
                        "interval": interval,
                        "events": "history",
                        "includePrePost": "false",
                    }
                )
                url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded_sym}?{query}"
                try:
                    payload = http_get_json(url)
                except HTTPError as exc:
                    if exc.code in (422, 404):
                        continue
                    raise

                chart = payload.get("chart", {})
                if chart.get("error"):
                    raise ValueError(f"yahoo response error: {chart['error']}")

                result = (chart.get("result") or [None])[0]
                if not result:
                    continue

                timestamps = result.get("timestamp") or []
                quote_data = ((result.get("indicators") or {}).get("quote") or [{}])[0]
                opens = quote_data.get("open") or []
                highs = quote_data.get("high") or []
                lows = quote_data.get("low") or []
                closes = quote_data.get("close") or []
                volumes = quote_data.get("volume") or []

                for i, ts_s in enumerate(timestamps):
                    try:
                        o = opens[i]
                        h = highs[i]
                        l = lows[i]
                        c = closes[i]
                        v = volumes[i] if i < len(volumes) and volumes[i] is not None else 0
                        if None in (o, h, l, c):
                            continue
                        ts_ms = int(ts_s) * 1000
                        merged[ts_ms] = Candle(
                            ts=ts_ms,
                            open=float(o),
                            high=float(h),
                            low=float(l),
                            close=float(c),
                            volume=float(v),
                        )
                    except (IndexError, TypeError, ValueError):
                        continue

                # Avoid too aggressive request bursts.
                time.sleep(0.05)

            candles: List[Candle] = []
            candles = [merged[k] for k in sorted(merged.keys())]
            normalized = candles
            if normalized:
                return normalized
        except (HTTPError, URLError, ValueError) as exc:
            last_error = exc
            continue

    if last_error:
        raise last_error
    return []


def history_days(candles: List[Candle]) -> float:
    if len(candles) < 2:
        return 0.0
    span_ms = candles[-1].ts - candles[0].ts
    return span_ms / (1000 * 60 * 60 * 24)


def is_sufficient(candles: List[Candle], min_days: int) -> bool:
    return history_days(candles) >= float(min_days)


def write_csv(path: Path, candles: List[Candle]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        for c in candles:
            dt = datetime.fromtimestamp(c.ts / 1000, tz=timezone.utc)
            writer.writerow(
                [
                    dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    f"{c.open:.6f}",
                    f"{c.high:.6f}",
                    f"{c.low:.6f}",
                    f"{c.close:.6f}",
                    f"{c.volume:.2f}",
                ]
            )


def count_existing_rows(path: Path) -> int:
    if not path.exists():
        return 0
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            # minus header
            return max(sum(1 for _ in f) - 1, 0)
    except OSError:
        return 0


def fetch_with_policy(symbol: str, timeframe: str, min_days: int, raw_dir: Path) -> dict:
    end_dt = now_utc()
    # Ask for an additional margin to improve chance of meeting min_days.
    start_dt = end_dt - timedelta(days=max(min_days + 14, 90))
    start_ms = to_ms(start_dt)
    end_ms = to_ms(end_dt)

    used_source = ""
    used_symbol = symbol
    notes = []

    try:
        bingx, bingx_symbol = fetch_bingx(symbol, timeframe, start_ms, end_ms)
        days = history_days(bingx)
        if bingx_symbol:
            used_symbol = bingx_symbol
        notes.append(f"bingx_symbol={used_symbol}")
        notes.append(f"bingx_days={days:.2f}")
        if is_sufficient(bingx, min_days):
            used_source = "bingx_api"
            candles = bingx
        else:
            notes.append("bingx_insufficient_fallback_to_yahoo")
            yahoo = fetch_yahoo(symbol, timeframe, start_ms, end_ms)
            yahoo_days = history_days(yahoo)
            notes.append(f"yahoo_days={yahoo_days:.2f}")
            if len(bingx) > len(yahoo):
                used_source = "bingx_api"
                candles = bingx
                notes.append("prefer_bingx_more_rows")
            elif len(yahoo) == 0 and len(bingx) > 0:
                used_source = "bingx_api"
                candles = bingx
                notes.append("prefer_bingx_yahoo_empty")
            else:
                used_source = "yahoo_finance"
                used_symbol = symbol
                candles = yahoo
    except (HTTPError, URLError, TimeoutError, ValueError) as exc:
        notes.append(f"bingx_error={type(exc).__name__}")
        yahoo = fetch_yahoo(symbol, timeframe, start_ms, end_ms)
        used_source = "yahoo_finance"
        used_symbol = symbol
        candles = yahoo

    out_name = f"{format_raw_symbol(symbol)}_{timeframe}_raw.csv"
    output_path = raw_dir / out_name
    prev_rows = count_existing_rows(output_path)
    if len(candles) == 0 and prev_rows > 0:
        notes.append(f"keep_existing_raw_rows={prev_rows}")
    else:
        write_csv(output_path, candles)

    return {
        "symbol": symbol,
        "timeframe": timeframe,
        "source": used_source,
        "fetched_symbol": used_symbol,
        "rows": len(candles),
        "history_days": round(history_days(candles), 2),
        "output": str(output_path),
        "notes": notes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch OHLC with fallback policy")
    parser.add_argument("--config", default="configs/project_config.json")
    args = parser.parse_args()

    cfg = load_config(Path(args.config))
    symbol = cfg["symbol"]
    timeframes = cfg.get("timeframes", [])
    data_cfg = cfg.get("data", {})
    raw_dir = Path(data_cfg.get("raw_dir", "data/raw"))
    source_policy = data_cfg.get("source_policy", {})
    minimum_days = int(source_policy.get("sufficiency_check", {}).get("minimum_history_days", 365))

    if not timeframes:
        print("No timeframes configured", file=sys.stderr)
        sys.exit(1)

    report = {
        "symbol": symbol,
        "minimum_history_days": minimum_days,
        "generated_at": now_utc().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "results": [],
    }

    failed = False
    for tf in timeframes:
        try:
            res = fetch_with_policy(symbol=symbol, timeframe=tf, min_days=minimum_days, raw_dir=raw_dir)
            report["results"].append(res)
            print(json.dumps(res, ensure_ascii=False))
            if res["rows"] == 0:
                failed = True
        except Exception as exc:  # pragma: no cover
            failed = True
            entry = {
                "symbol": symbol,
                "timeframe": tf,
                "error": f"{type(exc).__name__}: {exc}",
            }
            report["results"].append(entry)
            print(json.dumps(entry, ensure_ascii=False), file=sys.stderr)

    report_path = raw_dir / "fetch_report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"report={report_path}")
    if failed:
        sys.exit(2)


if __name__ == "__main__":
    main()
