"""Reliable launcher: owns its port, never opens the browser on another instance,
and logs why it stopped. Never stops another program and never contacts a provider
unless the owner types the activation phrase at an interactive prompt."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from unified.build_info import build_info, describe
from unified.market_data import (ACTIVATION_PHRASE, HOLIDAY_APPROVAL_PHRASE,
                                 HOLIDAY_CONTRACT, HOLIDAY_VALID_UNTIL, SOURCES,
                                 MarketDataService, MarketDataUnavailable, holiday_intervals)
from unified.server import (DEFAULT_DATA, ROOT, JournalInUse, UnifiedServer, journal_id,
                            open_workbench, serve)

LOG = Path.home() / ".trade-alerts" / "logs" / "launcher.log"
PORT_ATTEMPTS = 10


def log(message):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} "
                         f"pid={os.getpid()} {message}\n")
    except OSError:
        pass


def log_console_events():
    """Record window-close/logoff/Ctrl+C, which otherwise end Python silently."""
    if os.name != "nt":
        return
    import ctypes
    names = {0: "Ctrl+C", 1: "Ctrl+Break", 2: "console window closed", 5: "logoff", 6: "shutdown"}

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        log(f"stopping: {names.get(event, event)}")
        return 0  # keep default handling

    log_console_events.keep = handler
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)


def health(port, timeout=3):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            data = json.loads(r.read(100_000))
    except (OSError, ValueError):
        return None
    ours = isinstance(data, dict) and data.get("service") == "trade-alerts-unified"
    return data if ours else None


def owner_pid(port):
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                             timeout=10, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(f":{port}") and parts[2].endswith(":0"):
            return parts[-1]
    return None


def is_current(found, source, data_dir):
    return (bool(found) and found.get("mode") == source
            and (found.get("build") or {}).get("fingerprint") == build_info()["fingerprint"]
            and found.get("journal_id") == journal_id(data_dir))


def report_occupant(port, found):
    pid = owner_pid(port)
    where = f"port {port}" + (f", process {pid}" if pid else "")
    if found:
        other = (describe(found["build"]) if found.get("build")
                 else "an OLDER version that does not report its version")
        print(f"NOTE: another Trade Alerts is running ({where}): {other}; "
              f"data: {found.get('mode')}.")
    else:
        print(f"NOTE: {where} is used by another program.")
    log(f"port {port} occupied")


def find_journal_holder(preferred, source, data_dir, skip):
    """After a journal conflict: report running instances on nearby ports, and return
    the port of an identical one if there is one."""
    for port in range(preferred, min(preferred + PORT_ATTEMPTS, 65536)):
        if port == skip:
            continue
        try:
            UnifiedServer(("127.0.0.1", port), BaseHTTPRequestHandler).server_close()
            continue  # free
        except OSError:
            found = health(port)
        if is_current(found, source, data_dir):
            return port
        if found and port > skip and found.get("journal_id") in (None, journal_id(data_dir)):
            report_occupant(port, found)  # lower ports were already reported
    return None


def acquire_port(preferred, source, data_dir):
    """Return (server, None), or (None, port) if this exact version already runs."""
    last = min(preferred + PORT_ATTEMPTS, 65536) - 1
    for port in range(preferred, last + 1):
        try:
            return UnifiedServer(("127.0.0.1", port), BaseHTTPRequestHandler), None
        except OSError:
            found = health(port)
        if is_current(found, source, data_dir):
            return None, port
        report_occupant(port, found)
    raise OSError(f"no free port from {preferred} to {last}")


def open_when_ready(url, port, instance_id, browser):
    for _ in range(60):
        found = health(port)
        if found and found.get("instance_id") == instance_id:
            print(f"READY: {url}   (keep this window open; Ctrl+C stops the app)", flush=True)
            log(f"ready {url}")
            if browser:
                webbrowser.open(url)
            return
        time.sleep(.25)
    print("WARNING: the app did not answer its own health check.", flush=True)
    log("health check never answered")


def offer_holiday_closures(market, ask, now):
    """Separate owner approval of exact closure intervals. Declining changes nothing."""
    from src.live_contracts import SESSION_TZ
    if now >= HOLIDAY_VALID_UNTIL:
        return
    print("\n--- Holiday closures (optional, this window only) ---")
    for name, start, end in holiday_intervals():
        a, b = (t.astimezone(SESSION_TZ).strftime("%a %d %b %Y %H:%M") for t in (start, end))
        print(f"  {name.replace('_', ' ')}: no MNQ trading from {a} to {b} ET")
    print("Check these against https://www.cmegroup.com/trading-hours before approving.")
    print(f"Approval covers {HOLIDAY_CONTRACT} only. Without it, a holiday inside the last")
    print("7 days makes M01/M02/M04 report unclassified_history_gap.")
    print(f"To approve, type exactly:  {HOLIDAY_APPROVAL_PHRASE}")
    try:
        answer = ask("Or press Enter to skip: ").strip()
    except EOFError:
        answer = ""
    if answer != HOLIDAY_APPROVAL_PHRASE:
        print("Holiday closures NOT approved.")
        return
    market.approve_holidays(answer)
    log("holiday closures approved by typed phrase")
    print("Holiday closures approved for this window.")


def request_activation(market, *, ask=input, interactive=None, now=None):
    """Owner-only gate. Anything except the exact typed phrase leaves the feed off."""
    from src.live_contracts import is_scheduled_trading_minute
    print("\n--- ProjectX PRACTICE data: read-only authorization ---")
    print("Typing the phrase lets this window, until you close it:")
    print("  - read your ProjectX username and API key from .env and log in to ProjectX")
    print("  - download recent MNQ 1-minute history and stream MNQ quotes and trades")
    print("It cannot place, change or cancel orders. Market data stays in memory.")
    print("It may displace another app that uses the same ProjectX market-data session.")
    try:
        import websocket  # noqa: F401
    except ImportError:
        print("NOT READY: run  .venv\\Scripts\\python.exe -m pip install -r requirements-live-projectx.txt")
        return False
    now = now or datetime.now().astimezone()
    if (not is_scheduled_trading_minute(now)
            or any(start <= now < end for _, start, end in holiday_intervals())):
        print("MARKET CLOSED: MNQ is not trading now, so the freshness checks cannot pass.")
    if interactive is None:
        interactive = sys.stdin is not None and sys.stdin.isatty()
    if not interactive:
        print("No interactive keyboard: staying NOT ACTIVATED.")
        return False
    print(f"\nTo authorize, type exactly:  {ACTIVATION_PHRASE}")
    try:
        answer = ask("Or press Enter to start without connecting: ").strip()
    except EOFError:
        answer = ""
    if answer != ACTIVATION_PHRASE:
        print("NOT ACTIVATED. ProjectX was not contacted.")
        return False
    offer_holiday_closures(market, ask, now)
    try:
        market.activate(answer)
    except MarketDataUnavailable as exc:
        print(f"NOT ACTIVATED: {exc}. Check that .env has PROJECTX_USERNAME and PROJECTX_API_KEY.")
        return False
    log("practice read-only feed activated by typed phrase")
    print("ACTIVATED: practice, read-only. Close this window or press Ctrl+C to disconnect.")
    return True


def reuse(port, browser):
    url = f"http://127.0.0.1:{port}"
    print(f"This exact version is already running at {url}. No second copy was started.")
    log(f"already running {url}")
    if browser:
        webbrowser.open(url)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start Trade Alerts and keep it running")
    parser.add_argument("--port", type=int, default=8870, help="first port to try")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--source", choices=SOURCES, default="synthetic")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--request-activation", action="store_true",
                        help="offer the interactive practice read-only authorization prompt")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024-65535")
    if args.request_activation and args.source != "projectx-practice":
        parser.error("--request-activation needs --source projectx-practice")
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace", line_buffering=True)
    os.chdir(ROOT)
    log_console_events()
    build = build_info()
    print(f"Trade Alerts {describe(build)} | data: {args.source} | orders disabled")
    log(f"start {describe(build)} source={args.source}")
    server = workbench = market = None
    try:
        server, running = acquire_port(args.port, args.source, args.data_dir)
        if server is None:
            return reuse(running, not args.no_browser)
        port = server.server_address[1]
        url = f"http://127.0.0.1:{port}"
        try:
            workbench = open_workbench(args.data_dir, args.demo)
        except JournalInUse:
            running = find_journal_holder(args.port, args.source, args.data_dir, port)
            if running is None:
                raise
            return reuse(running, not args.no_browser)
        if port != args.port:
            print(f"Using free port {port} instead of {args.port}.")
        market = MarketDataService(args.source)
        activated = args.request_activation and request_activation(market)

        def ready(instance_id):
            open_when_ready(url, port, instance_id, not args.no_browser)
            if activated:
                from unified.practice_check import run
                run(url)

        serve(server, workbench, market, args.data_dir, on_start=lambda instance_id: threading.Thread(
            target=ready, args=(instance_id,), daemon=True).start())
        log("stopped: server loop ended")
        return 0
    except KeyboardInterrupt:
        print("\nStopped.")
        log("stopped: keyboard")
        return 0
    except JournalInUse:
        print("\nFAIL: the trading journal is already open in another Trade Alerts window.")
        print("Close that window, then run this launcher again. Any NOTE above says where it is.")
        print("Nothing was changed, and no other program was stopped.")
        log("failed: journal in use")
        return 4
    except OSError as exc:
        print(f"\nFAIL: {exc}")
        log(f"failed: {type(exc).__name__}")
        return 3
    except Exception as exc:
        traceback.print_exc()
        log(f"crashed: {type(exc).__name__}")
        return 1
    finally:
        if market:
            market.close()
        if server:
            server.server_close()
        if workbench:
            workbench.close()


if __name__ == "__main__":
    raise SystemExit(main())
