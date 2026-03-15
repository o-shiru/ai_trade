#!/usr/bin/env python3
"""Merge event/news timestamps into OHLC rows with windowed features.

Input OHLC schema:
  timestamp,open,high,low,close,volume

Input events schema:
  timestamp,impact,title

Output adds:
  events_lookback_count,high_impact_lookback
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import List


@dataclass
class Event:
    timestamp: datetime
    impact: str


def parse_ts(value: str) -> datetime:
    value = value.strip()
    if value.endswith("Z"):
        value = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError(f"timestamp must include timezone: {value}")
    return dt


def load_events(path: Path) -> List[Event]:
    events: List[Event] = []
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            events.append(Event(timestamp=parse_ts(row["timestamp"]), impact=(row.get("impact") or "").lower()))
    events.sort(key=lambda e: e.timestamp)
    return events


def main() -> None:
    parser = argparse.ArgumentParser(description="Merge event features into OHLC")
    parser.add_argument("--ohlc", required=True)
    parser.add_argument("--events", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--lookback-minutes", type=int, default=60)
    args = parser.parse_args()

    events = load_events(Path(args.events))
    lookback = timedelta(minutes=args.lookback_minutes)

    with Path(args.ohlc).open("r", newline="", encoding="utf-8-sig") as f_in, Path(args.output).open("w", newline="", encoding="utf-8") as f_out:
        reader = csv.DictReader(f_in)
        out_fields = list(reader.fieldnames or []) + ["events_lookback_count", "high_impact_lookback"]
        writer = csv.DictWriter(f_out, fieldnames=out_fields)
        writer.writeheader()

        left = 0
        right = 0
        n_events = len(events)

        for row in reader:
            ts = parse_ts(row["timestamp"])
            start = ts - lookback

            while left < n_events and events[left].timestamp < start:
                left += 1
            while right < n_events and events[right].timestamp <= ts:
                right += 1

            window = events[left:right]
            cnt = len(window)
            high_impact = any(ev.impact in {"high", "3", "red"} for ev in window)

            row["events_lookback_count"] = str(cnt)
            row["high_impact_lookback"] = "1" if high_impact else "0"
            writer.writerow(row)

    print("merge_completed")


if __name__ == "__main__":
    main()
