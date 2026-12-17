"""Synthetic contextual display fixtures, built through the real publication adapter."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from src.contextual_publication import publish_contextual_levels
from src.live_contracts import validate_snapshot, TIMEFRAMES

ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")
STEP = timedelta(minutes=1)


def et(value):
    return datetime.fromisoformat(value).replace(tzinfo=ET).astimezone(timezone.utc)


def build_context_fixture(case="developing"):
    s = json.loads((ROOT / "tests/fixtures/live_first/no_analysis.json").read_text())
    inst = s["instrument"]
    config = yaml.safe_load((ROOT / "config/sessions.yaml").read_text())
    at = et("2026-12-10T09:28" if case in ("developing", "missing") else "2026-12-10T09:30")
    stop = at - (timedelta(minutes=3) if case == "stale" else timedelta(0))
    bars = []
    for start,end in ((et("2026-12-09T09:30"),et("2026-12-09T16:00")),
                      (et("2026-12-09T18:00"),stop)):
        t = start
        while t < end:
            if not (case == "missing" and t == et("2026-12-10T03:00")):
                close = (t+STEP).isoformat()
                bars.append(dict(instrument=deepcopy(inst),timeframe="1m",
                    open_utc=t.isoformat(),close_utc=close,available_at_utc=close,
                    received_at_utc=close,completed=True,open=20050,high=20060,
                    low=20040,close=20050,volume=0))
            t += STEP
    last = bars[-1]
    s.update(snapshot_id="synthetic:context:"+case, as_of_utc=at.isoformat(),
             analysis_at_utc=at.isoformat(), last_completed_candle=last,
             session_et=dict(timezone="America/New_York",timestamp=at.astimezone(ET).isoformat(),
                             trading_date="2026-12-10",phase="premarket" if at.astimezone(ET).minute==28 else "rth"))
    age = (at-stop).total_seconds()
    feed = dict(connection="connected", freshness="stale" if case=="stale" else "fresh",
                last_received_utc=stop.isoformat(),age_seconds=age,completed_age_seconds=age,
                max_completed_age_seconds=90,reason="synthetic stale" if case=="stale" else None,warnings=[])
    s["feed"] = dict(feed,connection="disconnected",freshness="stale",reason="strategy gate")
    # All lower-timeframe readings available, 4h still warming up.
    for tf in TIMEFRAMES:
        if tf=="4h":
            continue
        # A completed reading at an aligned known historical candle.
        n=TIMEFRAMES[tf]
        start=stop.replace(second=0,microsecond=0)-timedelta(minutes=n+stop.minute%n)
        known=start+timedelta(minutes=n)
        r=s["timeframes"][tf]["snr"]
        r.update(value=0,direction="neutral",slope=None,change=None,history=[],
                 candle_utc=start.isoformat(),available_at_utc=known.isoformat(),
                 completed=True,availability="available")
    s=validate_snapshot(s,expected_namespace="synthetic")
    sidecar=publish_contextual_levels(s,bars,market_feed=feed,sessions_config=config)
    return dict(snapshot=s,candles={tf:bars[-240:] if tf=="1m" else [] for tf in TIMEFRAMES},
                contextual_levels=sidecar,
                analysis_gate=dict(state="feed_unhealthy" if case=="stale" else "warming_up",not_ready=["4h"]),
                provider_feed=feed,
                warmup={tf:dict(availability="warmup" if tf=="4h" else "available",
                                completed_bars=8 if tf=="4h" else 15,required_bars=15) for tf in TIMEFRAMES},
                warmup_snr={tf:s["timeframes"][tf]["snr"] for tf in TIMEFRAMES}), bars, config


def export_context_fixtures(out, manifest):
    for case in ("developing","final","missing","stale"):
        bundle,_,_=build_context_fixture(case)
        key="context_"+case
        (out/(key+".json")).write_text(json.dumps(bundle,allow_nan=False),encoding="utf-8")
        manifest.append(dict(id=key,label="Independent context: "+case))
