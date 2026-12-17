"""C03 benchmark harness. SYNTHETIC DATA ONLY; no provider, network or recording.

Times the existing production functions (imported, unmodified) on a deterministic
synthetic 1m series of full CME sessions:
  * src.live_first_runtime.aggregate          (1m -> 5m..4h, session aligned)
  * src.signed_snr.calculate_signed_snr      (per timeframe, completed frames)
  * src.signed_snr.build_multitimeframe_signed_snr

Usage:
    python tools/c03_benchmark.py OUTPUT.json [--sessions 1] [--repeats 3]

Numbers are wall-clock perf_counter on whatever machine runs this; they are not
an acceptance measurement. Keep --sessions small on shared machines.
"""
from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from src.live_contracts import TIMEFRAMES  # noqa: E402
from src.live_first_runtime import aggregate  # noqa: E402
from src.signed_snr import build_multitimeframe_signed_snr, calculate_signed_snr  # noqa: E402
from tests.fixtures.live_first.generate import instrument  # noqa: E402

UTC = timezone.utc
ET = ZoneInfo("America/New_York")
FIRST_SESSION = datetime(2026, 11, 2).date()  # Monday; consecutive weekday sessions


def iso(t):
    return t.astimezone(UTC).isoformat()


def synthetic_rows(sessions, seed=1):
    inst, rng = instrument(), random.Random(seed)
    rows, close, d, made = [], 80000, FIRST_SESSION, 0
    while made < sessions:
        if d.weekday() in (6, 0, 1, 2, 3):  # sessions open Sun-Thu 18:00 ET
            t0 = datetime(d.year, d.month, d.day, 18, tzinfo=ET).astimezone(UTC)
            for i in range(23 * 60):
                s = t0 + timedelta(minutes=i)
                e = s + timedelta(minutes=1)
                o = close
                c = o + rng.randint(-12, 12)
                h, l = max(o, c) + rng.randint(0, 6), min(o, c) - rng.randint(0, 6)
                rows.append({"instrument": dict(inst), "timeframe": "1m", "open_utc": iso(s),
                             "close_utc": iso(e), "available_at_utc": iso(e), "received_at_utc": iso(e),
                             "completed": True, "open": o / 4, "high": h / 4, "low": l / 4,
                             "close": c / 4, "volume": rng.randint(1, 500)})
                close = c
            made += 1
        d += timedelta(days=1)
    return rows


def timed(fn, repeats):
    samples = []
    result = None
    for _ in range(repeats):
        t = time.perf_counter_ns()
        result = fn()
        samples.append((time.perf_counter_ns() - t) / 1e6)
    return result, {"repeats": repeats, "min_ms": min(samples), "median_ms": statistics.median(samples),
                    "max_ms": max(samples)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("output")
    ap.add_argument("--sessions", type=int, default=1)
    ap.add_argument("--repeats", type=int, default=3)
    a = ap.parse_args(argv)
    if a.sessions < 1 or a.repeats < 1:
        ap.error("--sessions and --repeats must be >= 1")

    rows = synthetic_rows(a.sessions)
    inst = instrument()
    cutoff = rows[-1]["received_at_utc"]
    approved = [(x["close_utc"], y["open_utc"]) for x, y in zip(rows, rows[1:])
                if x["close_utc"] != y["open_utc"]]

    (completed, _, closures), agg = timed(lambda: aggregate(rows, None, inst, cutoff, approved), a.repeats)
    per_tf = {}
    for tf in TIMEFRAMES:
        _, per_tf[tf] = timed(lambda tf=tf: calculate_signed_snr(
            completed[tf], instrument=inst, timeframe=tf, as_of_utc=cutoff,
            known_closed_gaps=closures[tf]), a.repeats)
        per_tf[tf]["bars"] = len(completed[tf])
    _, multi = timed(lambda: build_multitimeframe_signed_snr(
        completed, instrument=inst, as_of_utc=cutoff, known_closed_gaps_by_timeframe=closures), a.repeats)

    report = {
        "label": "SYNTHETIC DATA ONLY - not a live or acceptance measurement",
        "generated_utc": datetime.now(UTC).isoformat(),
        "python": sys.version.split()[0], "platform": platform.platform(),
        "sessions": a.sessions, "minute_rows": len(rows),
        "aggregate": agg, "signed_snr_per_timeframe": per_tf, "signed_snr_multitimeframe": multi,
    }
    out = Path(a.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"aggregate_median_ms": agg["median_ms"],
                      "multitimeframe_median_ms": multi["median_ms"], "output": str(out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
