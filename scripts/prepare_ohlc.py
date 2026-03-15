#!/usr/bin/env python3
"""Normalize raw OHLC CSV into a consistent schema.

Output schema:
  timestamp,open,high,low,close,volume

Supports common sources such as Yahoo Finance and MT4/MT5 exports.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo


COLUMN_ALIASES = {
    "timestamp": ["timestamp", "datetime", "date", "time", "Date", "Datetime", "Timestamp"],
    "open": ["open", "Open", "<OPEN>"],
    "high": ["high", "High", "<HIGH>"],
    "low": ["low", "Low", "<LOW>"],
    "close": ["close", "Close", "Adj Close", "<CLOSE>"],
    "volume": ["volume", "Volume", "<TICKVOL>", "<VOL>"],
    "date": ["<DATE>"],
    "time": ["<TIME>"],
}


@dataclass
class Row:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


def resolve_column(headers: List[str], key: str) -> Optional[str]:
    for alias in COLUMN_ALIASES[key]:
        if alias in headers:
            return alias
    return None


def parse_timestamp(raw: Dict[str, str], ts_col: Optional[str], date_col: Optional[str], time_col: Optional[str], tz: ZoneInfo) -> datetime:
    if ts_col:
        text = raw[ts_col].strip()
    elif date_col and time_col:
        text = f"{raw[date_col].strip()} {raw[time_col].strip()}"
    else:
        raise ValueError("timestamp column not found")

    patterns = [
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y.%m.%d %H:%M:%S",
        "%Y.%m.%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
    ]
    parsed = None
    for p in patterns:
        try:
            parsed = datetime.strptime(text, p)
            break
        except ValueError:
            continue

    if parsed is None:
        # Last attempt for ISO timestamps.
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"unsupported timestamp format: {text}") from exc

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)

    return parsed.astimezone(ZoneInfo("UTC"))


def to_float(value: str, field: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid {field}: {value}") from exc


def load_rows(input_path: Path, timezone: str) -> List[Row]:
    tz = ZoneInfo(timezone)
    with input_path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        open_col = resolve_column(headers, "open")
        high_col = resolve_column(headers, "high")
        low_col = resolve_column(headers, "low")
        close_col = resolve_column(headers, "close")
        volume_col = resolve_column(headers, "volume")
        ts_col = resolve_column(headers, "timestamp")
        date_col = resolve_column(headers, "date")
        time_col = resolve_column(headers, "time")

        missing = [
            k
            for k, v in {
                "open": open_col,
                "high": high_col,
                "low": low_col,
                "close": close_col,
            }.items()
            if v is None
        ]
        if missing:
            raise ValueError(f"missing required columns: {', '.join(missing)}")

        rows: List[Row] = []
        for raw in reader:
            ts = parse_timestamp(raw, ts_col, date_col, time_col, tz)
            volume = to_float(raw[volume_col], "volume") if volume_col and raw.get(volume_col) else 0.0
            row = Row(
                timestamp=ts,
                open=to_float(raw[open_col], "open"),
                high=to_float(raw[high_col], "high"),
                low=to_float(raw[low_col], "low"),
                close=to_float(raw[close_col], "close"),
                volume=volume,
            )
            rows.append(row)

    return rows


def normalize(rows: Iterable[Row]) -> List[Row]:
    # Keep the last occurrence for duplicate timestamps, then sort ascending.
    dedup: Dict[datetime, Row] = {}
    for row in rows:
        if not (row.low <= min(row.open, row.close) and row.high >= max(row.open, row.close)):
            continue
        dedup[row.timestamp] = row

    return [dedup[k] for k in sorted(dedup.keys())]


def save_rows(rows: List[Row], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        for r in rows:
            writer.writerow(
                [
                    r.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    f"{r.open:.6f}",
                    f"{r.high:.6f}",
                    f"{r.low:.6f}",
                    f"{r.close:.6f}",
                    f"{r.volume:.2f}",
                ]
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare OHLC CSV")
    parser.add_argument("--input", required=True, help="Path to raw CSV")
    parser.add_argument("--output", required=True, help="Path to normalized CSV")
    parser.add_argument("--timezone", default="UTC", help="Timezone of naive input timestamps")
    args = parser.parse_args()

    rows = load_rows(Path(args.input), args.timezone)
    cleaned = normalize(rows)
    save_rows(cleaned, Path(args.output))

    print(f"input_rows={len(rows)}")
    print(f"output_rows={len(cleaned)}")


if __name__ == "__main__":
    main()
