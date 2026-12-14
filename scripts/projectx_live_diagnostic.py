"""Explicit local, read-only diagnostic. Never writes provider data."""
import argparse
import json
import time

from src.live_projectx import local_manager


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subscription", choices=("sim", "live"), required=True)
    parser.add_argument("--seconds", type=int, default=90)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 600:
        parser.error("seconds must be 1..600")
    manager = None
    try:
        manager = local_manager(live=args.subscription == "live")
        deadline = time.monotonic() + args.seconds
        while time.monotonic() < deadline:
            manager.step()
            result = manager.diagnostics()
            if result["quote_seen"] and result["trade_seen"] and result["completed_count"]:
                print(json.dumps(result))
                print("REST and both streaming event types observed; not parity or production readiness.")
                return 0
            time.sleep(.2)
        print(json.dumps(manager.diagnostics()))
        print("Inconclusive or failed: check entitlement, market hours and other API clients.")
        return 1
    except Exception:
        print("Diagnostic failed; verify local configuration and dependencies.")
        return 1
    finally:
        if manager:
            manager.close()


if __name__ == "__main__":
    raise SystemExit(main())
