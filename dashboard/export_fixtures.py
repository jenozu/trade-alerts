"""Publish read-only UI fixture bundles using the shared Python validators.
Run from repository root: python -m dashboard.export_fixtures
No engine execution, no market data, no historical experiment.
"""
import json
from datetime import datetime
from pathlib import Path
from src.live_contracts import validate_snapshot, validate_candle_series, TIMEFRAMES
from tests.fixtures.live_first.generate import history, session_snapshots, integrity_cases, aggregate_complete

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "public" / "fixtures"

def export():
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    def publish(key, label, snapshot, bars=None):
        s = validate_snapshot(snapshot, expected_namespace="synthetic")
        candles = {}
        for tf in TIMEFRAMES:
            known = [c for c in (bars or {}).get(tf, []) if
                     datetime.fromisoformat(c["received_at_utc"]) <= datetime.fromisoformat(s["as_of_utc"])
                     and datetime.fromisoformat(c["available_at_utc"]) <= datetime.fromisoformat(s["as_of_utc"])]
            # For stale/blocked states show only history at or before reported last receipt.
            received = s["feed"]["last_received_utc"]
            known = [c for c in known if received and datetime.fromisoformat(c["received_at_utc"]) <= datetime.fromisoformat(received)]
            known = known[-240:]
            if known:
                validate_candle_series(known, s["instrument"], tf)
            candles[tf] = known
        if not candles["1m"] and s["last_completed_candle"]:
            candles["1m"] = [s["last_completed_candle"]]
        if s["provisional_candle"]:
            c = s["provisional_candle"]
            candles[c["timeframe"]].append(c)
        (OUT / (key + ".json")).write_text(json.dumps({"snapshot":s,"candles":candles},allow_nan=False),encoding="utf-8")
        manifest.append({"id":key,"label":label})
    for case in ("bullish_continuation","bearish_continuation","weakening_momentum","failed_retest","neutral_chop","timeframe_disagreement","target_reached"):
        rows = history(case)
        snapshots = session_snapshots(case, rows)
        bars = {tf: aggregate_complete(rows,tf) for tf in TIMEFRAMES}
        publish(case,case.replace("_"," "),snapshots[-1],bars)
        if case == "bullish_continuation":
            for key in ("stale_snapshot","disconnected_snapshot","provisional_snapshot","missing_snr_snapshot"):
                publish(key,key.replace("_"," "),integrity_cases(rows,snapshots)[key],bars)
            for n in (2,3):
                publish("premarket_"+str(n), "Premarket "+snapshots[n]["session_et"]["timestamp"][11:16],snapshots[n],bars)
    for key in ("ready","no_analysis"):
        s = json.loads((ROOT.parent/"tests"/"fixtures"/"live_first"/(key+".json")).read_text(encoding="utf-8"))
        publish(key,key.replace("_"," "),s)
    from dashboard.context_fixtures import export_context_fixtures
    export_context_fixtures(OUT, manifest)
    (OUT/"manifest.json").write_text(json.dumps(manifest),encoding="utf-8")

if __name__ == "__main__":
    export()
