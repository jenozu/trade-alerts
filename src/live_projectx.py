"""Read-only, in-memory MNQ ProjectX adapter. Single-threaded ownership."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import math
import re
import time
from threading import RLock
from urllib.parse import urlencode

from src.live_contracts import (validate_instrument, validate_candle, validate_candle_series, validate_feed,
    TIMEFRAMES, candle_close, session_bucket, is_session_open, session_open_at_or_after,
    session_open_days_before, is_scheduled_trading_minute)
from src.projectx_client import (
    ProjectXClient, ProjectXHTTPError, ProjectXError, normalize_bars,
    parse_datetime_utc, http_post_json, credentials_from_environment, load_simple_env,
    HISTORY_ENDPOINT, MAX_BARS_PER_REQUEST, format_api_datetime,
)

MINUTE = timedelta(minutes=1)
HUB = "wss://rtc.topstepx.com/hubs/market"
SUBSCRIPTIONS = ("SubscribeContractQuotes", "SubscribeContractTrades")
ENDPOINTS = {"/api/Auth/loginKey", "/api/Auth/validate", "/api/Contract/search",
             "/api/History/retrieveBars"}
RS = "\x1e"


class FeedError(RuntimeError):
    """Only fixed, sanitized error codes cross the adapter boundary."""


def now_utc():
    return datetime.now(timezone.utc)


def minute(t):
    if t.tzinfo is None:
        raise FeedError("naive_clock")
    return t.astimezone(timezone.utc).replace(second=0, microsecond=0)


def iso(t):
    return t.astimezone(timezone.utc).isoformat()


def stamp(s):
    return parse_datetime_utc(s)


def price(p):
    if isinstance(p, bool) or not isinstance(p, (int, float)) or not math.isfinite(p):
        raise FeedError("invalid_price")
    if p <= 0 or Decimal(str(p)) % Decimal(".25"):
        raise FeedError("invalid_price")
    return float(p)


def size(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or int(v) != v:
        raise FeedError("invalid_volume")
    return int(v)


def active_instrument(rows):
    matches = []
    for r in rows:
        if r.get("symbolId") != "F.US.MNQ" or r.get("activeContract") is not True:
            continue
        match = re.fullmatch(r"CON\.F\.US\.MNQ\.([HMUZ]\d{1,2})", str(r.get("id")))
        if not match or r.get("name") not in ("MNQ" + match.group(1), "MNQ" + match.group(1)[0] + match.group(1)[-1]):
            raise FeedError("invalid_active_contract")
        if r.get("tickSize") != .25 or r.get("tickValue") != .5:
            raise FeedError("invalid_contract_metadata")
        matches.append(r)
    if len(matches) != 1:
        raise FeedError("active_contract_not_unique")
    r = matches[0]
    return validate_instrument(dict(symbol="MNQ", contract_id=r["id"], contract_name=r["name"],
        tick_size=.25, tick_value=.5, point_multiplier=2, currency="USD",
        rollover_id=r["id"], data_source="projectx_live", metadata_verified=True))


class ReadOnlyREST(ProjectXClient):
    """Reuse legacy login, search and history; never expose provider error text."""
    def __init__(self, *, username, api_key, live, requester=http_post_json,
                 monotonic=time.monotonic, sleep_func=time.sleep):
        super().__init__(username=username, api_key=api_key, live=live,
                         requester=requester, sleep_func=sleep_func, max_retries=1)
        self._mono = monotonic
        self._issued = None
        self._next_request = 0.0

    def _post(self, endpoint, payload, *, token=None):
        if endpoint not in ENDPOINTS:
            raise FeedError("endpoint_denied")
        delay = self._next_request - self._mono()
        if delay > 0:
            self._sleep(delay)
        self._next_request = self._mono() + 1.0
        try:
            result = super()._post(endpoint, payload, token=token)
        except ProjectXHTTPError as exc:
            # Legacy transport does not expose Retry-After. Use conservative floor.
            if exc.status_code == 429:
                self._next_request = self._mono() + 60
            raise ProjectXHTTPError("rest_http_error", status_code=exc.status_code) from None
        except Exception:
            raise FeedError("rest_request_failed") from None
        if result.get("success") is not True or result.get("errorCode") != 0:
            raise FeedError("rest_api_rejected")
        return result

    def authenticate(self, *, force=False):
        if force or not self._token or self._issued is None:
            self.invalidate()
            token = super().authenticate(force=True)
            self._issued = self._mono()
            return token
        if self._mono() - self._issued >= 23 * 3600:
            try:
                result = self._post("/api/Auth/validate", {}, token=self._token)
                token = result.get("newToken")
                if not isinstance(token, str) or not token:
                    raise FeedError("refresh_failed")
                self._token = token
                self._issued = self._mono()
            except ProjectXHTTPError as exc:
                if exc.status_code != 401:
                    raise
                return self.authenticate(force=True)
        return self._token

    def invalidate(self):
        self._token = None
        self._issued = None

    def retrieve_native_bars(self, *, contract_id, start_time, end_time, unit, unit_number, chunk_days=20):
        """Provider-aggregated completed bars for one exact contract (read-only)."""
        out, cursor = [], start_time
        while cursor < end_time:
            chunk_end = min(cursor + timedelta(days=chunk_days), end_time)
            response = self._authorized_post(HISTORY_ENDPOINT, {
                "contractId": contract_id, "live": self.live,
                "startTime": format_api_datetime(cursor), "endTime": format_api_datetime(chunk_end),
                "unit": unit, "unitNumber": unit_number, "limit": MAX_BARS_PER_REQUEST,
                "includePartialBar": False})
            bars = response.get("bars")
            if not isinstance(bars, list):
                raise FeedError("rest_api_rejected")
            if len(bars) >= MAX_BARS_PER_REQUEST:
                raise FeedError("history_response_truncated")
            out.extend(b for b in bars if isinstance(b, dict))
            cursor = chunk_end
        return out


class MarketHub:
    """Minimal SignalR JSON/WebSocket client, fixed TLS endpoint, no UserHub."""
    def __init__(self, token, *, connector=None, monotonic=time.monotonic):
        self._mono = monotonic
        self._buffer = ""
        self._frames = deque()
        self._events = deque()
        self._id = 0
        self._last_rx = self._last_tx = self._mono()
        self._ws = None
        if connector is None:
            import websocket
            websocket.enableTrace(False)
            connector = websocket.create_connection
        try:
            self._ws = connector(HUB + "?" + urlencode({"access_token": token}),
                                 timeout=5, redirect_limit=0)
            self._send({"protocol": "json", "version": 1})
            deadline = self._mono() + 10
            while self._mono() < deadline:
                frame = self._read()
                if frame is not None:
                    if frame != {}:
                        raise FeedError("hub_handshake_rejected")
                    return
            raise FeedError("hub_handshake_timeout")
        except Exception as exc:
            self.close()
            if getattr(exc, "status_code", None) == 429:
                raise FeedError("hub_rate_limited") from None
            if getattr(exc, "status_code", None) == 401:
                raise FeedError("hub_logout") from None
            raise FeedError("hub_handshake_failed") from None

    def _send(self, frame):
        self._ws.send(json.dumps(frame, separators=(",", ":")) + RS)
        self._last_tx = self._mono()

    def _read(self):
        if not self._frames:
            try:
                data = self._ws.recv()
            except Exception as exc:
                if isinstance(exc, TimeoutError) or type(exc).__name__ == "WebSocketTimeoutException":
                    return None
                raise FeedError("hub_disconnected") from None
            if not data or not isinstance(data, str):
                raise FeedError("hub_disconnected")
            self._last_rx = self._mono()
            self._buffer += data
            if len(self._buffer) > 4_000_000:
                raise FeedError("hub_frame_limit")
            parts = self._buffer.split(RS)
            self._buffer = parts.pop()
            for part in parts:
                if part:
                    self._frames.append(json.loads(part))
        return self._frames.popleft() if self._frames else None

    def _handle(self, frame):
        if frame is None:
            if self._mono() - self._last_rx > 35:
                raise FeedError("hub_timeout")
            return
        if frame.get("type") == 7:
            raise FeedError("hub_disconnected")
        if frame.get("type") == 1:
            target = frame.get("target")
            if target == "GatewayLogout":
                raise FeedError("hub_logout")
            if target == "GatewayMarketDataReplaced":
                raise FeedError("market_data_replaced")
            if target in ("GatewayQuote", "GatewayTrade"):
                if len(self._events) >= 10000:
                    raise FeedError("hub_event_limit")
                self._events.append((target, frame.get("arguments"), now_utc()))

    def subscribe(self, contract_id):
        for method in SUBSCRIPTIONS:
            self._id += 1
            invocation = str(self._id)
            self._send({"type": 1, "invocationId": invocation, "target": method,
                        "arguments": [contract_id]})
            deadline = self._mono() + 10
            while self._mono() < deadline:
                f = self._read()
                if f is not None and f.get("type") == 3 and f.get("invocationId") == invocation:
                    if f.get("result") == 4:
                        raise FeedError("market_data_replaced")
                    if "error" in f or f.get("result") not in (None, 0):
                        raise FeedError("subscription_rejected")
                    break
                self._handle(f)
            else:
                raise FeedError("subscription_timeout")

    def poll(self):
        if self._mono() - self._last_tx >= 10:
            self._send({"type": 6})
        if not self._events:
            self._handle(self._read())
        return self._events.popleft() if self._events else None

    def close(self):
        if self._ws is not None:
            try:
                self._ws.close(timeout=1)
            except Exception:
                pass
            self._ws = None


def candle(instrument, start, received, o, h, l, c, v, completed):
    own = dict(instrument, data_source="projectx_history" if completed else "projectx_live")
    end = start + MINUTE
    return validate_candle(dict(instrument=own, timeframe="1m", open_utc=iso(start),
        close_utc=iso(end), available_at_utc=iso(received), received_at_utc=iso(received),
        completed=completed, open=price(o), high=price(h), low=price(l), close=price(c),
        volume=None if v is None else size(v)), instrument, iso(received))


# ProjectX native units: 2 = minute, 3 = hour. Native 4h bars are anchored to the
# CME 18:00 ET session open with a shortened 14:00-17:00 ET final bar.
NATIVE_UNITS = {"5m": (2, 5), "15m": (2, 15), "30m": (2, 30), "1h": (3, 1), "4h": (3, 4)}
SEED_MIN_BARS = 15  # one full signed SNR warmup (PERIOD + 1)
SEED_REJECTIONS = ("unaligned_seed_bar", "conflicting_seed_bar", "invalid_seed_bar",
                   "snr_seed_cross_check_failed", "history_response_truncated")
# Owner-approved A05 policy: zero unexplained omissions by default.
# The optional bound is historical ATR initialization only, NOT evidence of
# no trades. Production startup has no option enabling this exception.
SEED_MAX_HISTORICAL_ATR_OMISSION_MINUTES = 59
SEED_CALENDAR_POLICY = "regular_schedule_only"
SEED_POLICY_VERSION = "a05-owner-policy-v1"


def _closed_minutes(closures):
    """Reviewed [start, end) closure intervals as validated UTC pairs."""
    out = []
    for pair in closures:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("closure pair required")
        lo, hi = stamp(pair[0]), stamp(pair[1])
        if not lo < hi or lo != minute(lo) or hi != minute(hi):
            raise ValueError("invalid closure interval")
        out.append((lo, hi))
    return out


def _unexplained_minutes(a, b):
    """Scheduled trading minutes absent from the response; no holiday override."""
    t = a
    while t < b:
        if is_scheduled_trading_minute(t):
            yield t
        t += MINUTE


def _missing_runs(minutes):
    """Consecutive scheduled missing minutes; a halt breaks a run."""
    previous = None
    run = longest = 0
    for t in minutes:
        run = run + 1 if previous is not None and t == previous + MINUTE else 1
        longest = max(longest, run)
        previous = t
    return longest


def _seed_bars(rows, start, end):
    """Exact-minute provider bars inside [start, end); conflicting duplicates refused."""
    out = {}
    for raw in rows:
        t = stamp(raw["t"])
        if t != minute(t):
            raise FeedError("unaligned_seed_bar")
        if not start <= t < end:
            continue  # API boundary inclusion is not guaranteed
        bar = (price(raw["o"]), price(raw["h"]), price(raw["l"]), price(raw["c"]), size(raw["v"]))
        if not bar[2] <= min(bar[0], bar[3]) <= max(bar[0], bar[3]) <= bar[1]:
            raise FeedError("invalid_seed_bar")
        if out.setdefault(t, bar) != bar:
            raise FeedError("conflicting_seed_bar")
    return dict(sorted(out.items()))


def build_snr_seed(instrument, minute_rows, native_rows, start, end, received, max_bars,
                   closures=(), *, allow_historical_atr_omissions=False):
    """Longest validated same-contract suffix, ending at the observation start.

    Cross-check 1m aggregation against native OHLCV, including leading and
    trailing response boundaries. The default rejects every unexplained
    scheduled minute, even if both histories omit it. An explicitly authorized
    historical ATR exception may accept runs <= 59 minutes; if ANY retained
    omission is accepted, ALL historical bars are ATR-only (no historical
    closes, change or slope used as momentum inputs). No prices are fabricated.

    A05 D1: supplied holiday intervals are candidates only. Validate their
    shape but grant no permissions until separately reviewed product-specific
    CME evidence and owner approval exist. Regular CME halts/weekends only.
    """
    if type(allow_historical_atr_omissions) is not bool:
        raise ValueError("explicit historical ATR omission policy required")
    if not (is_session_open(start) and is_session_open(end) and start < end <= received):
        raise FeedError("invalid_seed_window")
    candidates = _closed_minutes(closures)
    minutes = _seed_bars(minute_rows, start, end)
    built, bad = {}, [t + MINUTE for t in minutes if not is_scheduled_trading_minute(t)]
    if not minutes:
        raise FeedError("snr_seed_cross_check_failed")
    accepted = []
    times = list(minutes)
    bound = SEED_MAX_HISTORICAL_ATR_OMISSION_MINUTES if allow_historical_atr_omissions else 0
    for a, b in zip([start] + [t + MINUTE for t in times], times + [end]):
        if a >= b:
            continue
        omitted = list(_unexplained_minutes(a, b))
        if _missing_runs(omitted) > bound:
            bad.append(b)
        elif omitted:
            accepted.extend(omitted)
    for tf in TIMEFRAMES:
        if tf == "1m":
            continue
        groups = {}
        for t, b in minutes.items():
            if not is_scheduled_trading_minute(t):
                continue
            bounds = session_bucket(tf, t)
            if bounds is not None:
                groups.setdefault(bounds[0], []).append(b)
        built[tf] = {t: (g[0][0], max(x[1] for x in g), min(x[2] for x in g), g[-1][3], sum(x[4] for x in g))
                     for t, g in groups.items()}
        provider = _seed_bars(native_rows[tf], start, end)
        bad += [(session_bucket(tf, t) or (t, t + timedelta(minutes=TIMEFRAMES[tf])))[1]
                for t in built[tf].keys() | provider.keys() if built[tf].get(t) != provider.get(t)]
    verified = session_open_at_or_after(max(bad)) if bad else start
    if verified >= end or not any(t >= verified for t in minutes):
        raise FeedError("snr_seed_cross_check_failed")
    own = dict(instrument, data_source="projectx_history")
    def make(tf, t, bar):
        return validate_candle(dict(instrument=own, timeframe=tf, open_utc=iso(t),
            close_utc=iso(candle_close(tf, t)), available_at_utc=iso(received),
            received_at_utc=iso(received), completed=True, open=bar[0], high=bar[1],
            low=bar[2], close=bar[3], volume=bar[4]), instrument, iso(received))
    candles = {"1m": [make("1m", t, b) for t, b in minutes.items() if t >= verified][-max_bars:]}
    for tf, bars in built.items():
        candles[tf] = [make(tf, t, b) for t, b in bars.items() if t >= verified][-max_bars:]
    explained = {}
    for tf, series in candles.items():
        pairs = validate_candle_series(series, instrument, tf, iso(received))
        if series and stamp(series[-1]["close_utc"]) < end:
            pairs.append((series[-1]["close_utc"], iso(end)))
        explained[tf] = [list(p) for p in pairs]
    omitted = [t for t in accepted if t >= verified]
    runs = sum(i == 0 or t != omitted[i-1] + MINUTE for i, t in enumerate(omitted))
    affected = {tf: len({session_bucket(tf, t)[0] for t in omitted}) for tf in TIMEFRAMES}
    return dict(start_utc=iso(verified), end_utc=iso(end), candles=candles,
                explained_gaps=explained,
                diagnostics=dict(policy_version=SEED_POLICY_VERSION,
                    calendar_policy=SEED_CALENDAR_POLICY, candidate_closures=len(candidates),
                    reviewed_closures=0, unverified_omission_runs=runs,
                    unverified_omission_minutes=len(omitted),
                    longest_unverified_omission_minutes=_missing_runs(omitted),
                    affected_buckets=affected,
                    historical_atr_exception_enabled=allow_historical_atr_omissions,
                    historical_atr_only=bool(omitted)))


def ohlc(prints):
    # Exchange time, then arrival order (no documented sequence for ties).
    prices = [p for _, _, p in sorted(prints, key=lambda x: (x[0], x[1]))]
    return prices[0], max(prices), min(prices), prices[-1]


def tie_order_explains(prints, preview, final):
    # True when only open/close differ and each REST value is a price printed at
    # the same exchange timestamp as the preview's first/last print: prints with
    # equal timestamps have no documented sequence, so arrival order is a guess.
    if preview[1:3] != final[1:3]:
        return False
    first, last = min(t for t, _, _ in prints), max(t for t, _, _ in prints)
    return (final[0] in {p for t, _, p in prints if t == first}
            and final[3] in {p for t, _, p in prints if t == last})


class CandleStore:
    """REST-authoritative completed candles; trade-only provisional OHLC."""
    def __init__(self, instrument, *, known_closed_gaps=(), max_bars=60000):
        self.instrument = validate_instrument(instrument)
        self.known_closed_gaps = set(known_closed_gaps)
        self.max_bars = max_bars
        self.bars = {}
        self._validated = {}  # open time -> validated copy of self.bars[t]
        self.trades = {}
        self.preview_start = None
        self.last_trade = self.last_quote = self.last_event = None
        self.last_trade_time = self.last_quote_time = None
        self.quote = None
        self.quote_field_times = {}
        self.correction = False
        self.ambiguous = False
        self.duplicates = self.late = self.mismatches = 0
        self.quote_count = self.trade_count = 0
        self.preview_checks = self.preview_differences = 0
        # Count-only diagnostics for preview/REST differences (no prices exposed).
        self.boundary_late = self.preview_tie_order_differences = self.preview_partial_minutes = 0
        self.stream_started = None
        self.preview_field_differences = dict.fromkeys(("open", "high", "low", "close"), 0)
        self.closed_previews = {}
        self.boundary_trades = {}
        # Same-contract pre-observation signed SNR seed (in memory only).
        self.snr_seed = None
        self.seed_status = None
        self.observation_start = None

    def clear_stream(self):
        self.trades.clear()
        self.closed_previews.clear()
        self.boundary_trades.clear()
        self.stream_started = None
        self.preview_start = None
        self.last_trade = self.last_quote = self.last_event = None
        self.last_trade_time = self.last_quote_time = None
        self.quote = None
        self.quote_field_times = {}
        self.ambiguous = False

    def ingest(self, target, args, received):
        if target not in ("GatewayQuote", "GatewayTrade"):
            return
        if not isinstance(args, list) or len(args) != 2:
            raise FeedError("invalid_event_shape")
        cid, data = args
        if self.stream_started is None:
            self.stream_started = received
        if cid != self.instrument["contract_id"]:
            self.mismatches += 1
            return
        if target == "GatewayTrade" and isinstance(data, list):
            # Observed live (2026-12-14): MarketHub batches prints, one message
            # carrying a list of trade objects. Each print is validated alone.
            for item in data:
                self._ingest_one(target, item, received)
            return
        self._ingest_one(target, data, received)

    QUOTE_FIELDS = ("lastPrice", "bestBid", "bestAsk")

    def _ingest_one(self, target, data, received):
        if not isinstance(data, dict):
            raise FeedError("invalid_event_shape")
        key = "symbol" if target == "GatewayQuote" else "symbolId"
        if data.get(key) != "F.US.MNQ":
            raise FeedError("event_symbol_mismatch")
        t = stamp(data["timestamp"])
        if t > received:
            raise FeedError("future_event")
        if received - t > timedelta(seconds=30):
            self.late += 1
            return
        if target == "GatewayQuote":
            self.quote_count += 1
            # Observed live: quotes are partial updates (often bid/ask only, no
            # lastPrice). Merge present fields onto the previous quote; a field
            # never yet received stays None. Quotes never build candles.
            present = {k: price(data[k]) for k in self.QUOTE_FIELDS if data.get(k) is not None}
            if not present:
                raise FeedError("invalid_event_shape")
            if self.last_quote_time is None or t >= self.last_quote_time:
                prior = self.quote or (None,) * len(self.QUOTE_FIELDS)
                self.quote = tuple(present.get(k, prior[i]) for i, k in enumerate(self.QUOTE_FIELDS))
                # Only fields actually present in this update get its timestamp;
                # a carried-forward value keeps the time it was last reported.
                self.quote_field_times.update({k: t for k in present})
                self.last_quote_time, self.last_quote = t, received
                self.last_event = max(filter(None, (self.last_event, received)))
            return
        self.trade_count += 1
        p, v = price(data["price"]), size(data["volume"])
        start = minute(t)
        if start != minute(received):
            self.late += 1
            if start == minute(received) - MINUTE and start not in self.bars:
                # A print of the previous minute delivered after the local minute
                # turned over (observed live: ~115 of 116 late prints, the final
                # prints of almost every minute). It never changes the current
                # provisional candle or freshness; it completes the closed minute's
                # preview so the preview/REST check compares like with like.
                self.boundary_late += 1
                self.boundary_trades.setdefault(start, []).append((t, received, p))
                while len(self.boundary_trades) > 60:
                    del self.boundary_trades[min(self.boundary_trades)]
            return
        if self.preview_start != start:
            self._seal_preview(received)
            self.trades.clear()
            self.preview_start = start
            self.ambiguous = False
        key = (t, p, v, data.get("type"))
        if key in self.trades:
            self.duplicates += 1
            # No documented unique trade identifier: indistinguishable legitimate
            # prints and replay duplicates cannot be separated. Never certify volume.
            self.ambiguous = True
            return
        if len(self.trades) >= 100000:
            raise FeedError("trade_buffer_limit")
        self.trades[key] = received
        if self.last_trade_time is None or t > self.last_trade_time:
            self.last_trade_time, self.last_trade = t, received
        self.last_event = max(filter(None, (self.last_event, received)))

    def _seal_preview(self, as_of):
        if self.preview_start is None or self.preview_start + MINUTE > as_of or not self.trades:
            return
        if self.preview_start in self.bars or self.preview_start in self.closed_previews:
            return
        if self.stream_started is None or self.preview_start < self.stream_started:
            # The stream (re)started inside this minute: earlier prints were never
            # observed, so the preview is partial and is not compared with REST.
            self.preview_partial_minutes += 1
            return
        self.closed_previews[self.preview_start] = [(k[0], r, k[1]) for k, r in self.trades.items()]
        if len(self.closed_previews) > 60:
            del self.closed_previews[min(self.closed_previews)]

    def provisional(self, as_of):
        if self.preview_start != minute(as_of):
            return None
        visible = [(k, r) for k, r in self.trades.items() if r <= as_of]
        if not visible:
            return None
        # Ties have no documented exchange sequence; arrival order is a preview only.
        visible.sort(key=lambda item: (item[0][0], item[1]))
        prices = [k[1] for k, _ in visible]
        receipt = max(r for _, r in visible)
        return candle(self.instrument, self.preview_start, receipt, prices[0],
                      max(prices), min(prices), prices[-1], None, False)

    def reconcile(self, rows, *, start, end, received):
        if not rows:
            return
        for raw in rows:
            stamp(raw["t"])  # reject naive provider timestamps before pandas coercion
            for field in ("o", "h", "l", "c"):
                price(raw[field])
            size(raw["v"])
        self._seal_preview(received)
        df = normalize_bars(rows, symbol="MNQ", contract_label=self.instrument["contract_name"],
                            contract_id=self.instrument["contract_id"])
        incoming = {}
        for r in df.itertuples(index=False):
            t = r.timestamp.to_pydatetime()
            if t != minute(t):
                raise FeedError("unaligned_rest_bar")
            if not start <= t < end or t + MINUTE > received:
                # API boundary inclusion is not guaranteed; ignore outside interval.
                continue
            incoming[t] = candle(self.instrument, t, received, r.open, r.high, r.low,
                                 r.close, r.volume, True)
        if not incoming:
            return
        latest = max(self.bars, default=None)
        for t, c in incoming.items():
            old = self.bars.get(t)
            if old is not None:
                if any(old[k] != c[k] for k in ("open", "high", "low", "close", "volume")):
                    self.correction = True
            elif latest is not None and t < latest:
                # A repaired hole changes the engine's cumulative completed prefix.
                self.correction = True
        if self.correction:
            raise FeedError("completed_prefix_changed")
        if len(self.bars.keys() | incoming.keys()) > self.max_bars:
            raise FeedError("history_capacity_requires_new_epoch")
        for t, c in incoming.items():
            prints = self.closed_previews.pop(t, None)
            late = self.boundary_trades.pop(t, [])
            if prints is not None:
                self.preview_checks += 1
                final = tuple(c[k] for k in ("open", "high", "low", "close"))
                prints = prints + late
                preview = ohlc(prints)
                if preview != final:
                    self.preview_differences += 1
                    for name, a, b in zip(self.preview_field_differences, preview, final):
                        self.preview_field_differences[name] += a != b
                    if tie_order_explains(prints, preview, final):
                        self.preview_tie_order_differences += 1
            self.bars.setdefault(t, c)

    def completed(self, as_of):
        """Detached validated copies. A bar is validated in full when first read
        and again if the stored record changes; revalidating seven days of
        unchanged bars on every read made each module request take seconds."""
        out = []
        for t in sorted(self.bars):
            bar = self.bars[t]
            if stamp(bar["received_at_utc"]) > as_of:
                continue
            known = self._validated.get(t)
            if known != bar:
                known = self._validated[t] = validate_candle(bar, self.instrument, iso(as_of))
            out.append(dict(known, instrument=dict(known["instrument"])))
        return out

    def health(self, as_of, *, connection, max_receipt_age, max_completed_age, minimum_bars,
               bars=None):
        bars = self.completed(as_of) if bars is None else bars
        gaps = validate_candle_series(bars, self.instrument, "1m", iso(as_of))
        gaps = [g for g in gaps if g not in self.known_closed_gaps]
        receipt = self.last_event if self.last_event and self.last_event <= as_of else None
        event_age = (as_of-receipt).total_seconds() if receipt else None
        bar_age = (as_of-stamp(bars[-1]["close_utc"])).total_seconds() if bars else None
        trade_age = (as_of-self.last_trade).total_seconds() if self.last_trade and self.last_trade <= as_of else None
        source_age = (as_of-self.last_trade_time).total_seconds() if self.last_trade_time and self.last_trade_time <= as_of else None
        warnings = []
        if gaps:
            warnings.append("unclassified_candle_gaps")
        if self.correction:
            warnings.append("completed_prefix_changed")
        if len(bars) < minimum_bars:
            warnings.append("warmup_insufficient")
        if self.ambiguous:
            warnings.append("indistinguishable_trade_duplicates")
        if connection != "connected":
            freshness, reason = "stale", "connection_not_ready"
        elif self.correction or gaps or len(bars) < minimum_bars:
            freshness, reason = "degraded", "completed_history_integrity"
        elif event_age is None or event_age > max_receipt_age or trade_age is None or trade_age > max_receipt_age or source_age is None or source_age > max_receipt_age:
            freshness, reason = "stale", "trade_stream_stale"
        elif bar_age is None or bar_age > max_completed_age:
            freshness, reason = "stale", "completed_bar_stale"
        else:
            freshness, reason = "fresh", None
        return validate_feed(dict(connection=connection, freshness=freshness,
            last_received_utc=iso(receipt) if receipt else None, age_seconds=event_age,
            completed_age_seconds=bar_age, max_completed_age_seconds=max_completed_age,
            reason=reason, warnings=warnings), iso(as_of))


class ConnectionManager:
    """Caller drives step() on one thread. No background workers or disk writes."""
    def __init__(self, rest, *, hub_factory=MarketHub, clock=now_utc,
                 monotonic=time.monotonic, warmup_days=14, max_receipt_age=15,
                 max_completed_age=90, minimum_bars=3600, known_closed_gaps=(),
                 rollover_start=None, snr_seed_days=0, snr_seed_max_bars=500,
                 snr_seed_closures=()):
        if min(warmup_days, max_receipt_age, max_completed_age, minimum_bars) <= 0:
            raise ValueError("positive settings required")
        # Optional same-contract signed SNR seed (ATR initialization) from history
        # before the observation start. Explicit opt-in, rollover startup only.
        # snr_seed_closures: unverified holiday candidates, never permissions.
        # Production always uses the strict default; optional historical ATR
        # exception is implemented/tested in the builder but not exposed here.
        if type(snr_seed_days) is not int or snr_seed_days < 0 or type(snr_seed_max_bars) is not int \
                or snr_seed_max_bars < SEED_MIN_BARS or (snr_seed_days and rollover_start is None) \
                or (snr_seed_closures and not snr_seed_days):
            raise ValueError("invalid signed SNR seed settings")
        _closed_minutes(snr_seed_closures)
        self.seed_days, self.seed_max_bars = snr_seed_days, snr_seed_max_bars
        self.seed_closures = tuple(tuple(p) for p in snr_seed_closures)
        # Optional, explicit rollover-based startup (see docs/LIVE_ROLLOVER_STARTUP.md).
        # None keeps the default rolling warmup window. When set, history is never
        # requested before start_utc, and only for the exact named contract: if the
        # active contract differs, the feed refuses rather than reusing the policy.
        self.rollover_start = None
        if rollover_start is not None:
            cid, start = rollover_start["contract_id"], stamp(rollover_start["history_start_utc"])
            if not isinstance(cid, str) or not cid or start.second or start.microsecond:
                raise ValueError("rollover start needs an exact contract and whole-minute UTC start")
            self.rollover_start = (cid, start)
        self.rest, self.factory, self.clock, self.mono = rest, hub_factory, clock, monotonic
        self.warmup_days, self.receipt_age, self.completed_age = warmup_days, max_receipt_age, max_completed_age
        self.minimum_bars, self.known_closed_gaps = minimum_bars, known_closed_gaps
        self.store = self.hub = None
        self.connection = "disconnected"
        self.reason = "not_started"
        self.retry_at = self.next_reconcile = self.next_discover = 0
        self.failures = self.generation = self.replacements = 0
        self.session_token = None
        self.closed = False
        # Guards the candle store between the feed thread and readers. Held only
        # to change or copy it, never across a network call.
        self.lock = RLock()

    def _close_hub(self):
        if self.hub:
            try:
                self.hub.close()
            except Exception:
                pass
        self.hub = None
        self.session_token = None
        if self.store:
            with self.lock:
                self.store.clear_stream()

    def close(self):
        self._close_hub()
        self.closed = True
        self.connection = "disconnected"
        self.rest.invalidate()

    def _history(self, *, warmup=False):
        end = minute(self.clock())
        seed_end = None
        if warmup or not self.store.bars:
            start = end - timedelta(days=self.warmup_days)
            if self.rollover_start is not None:
                cid, roll = self.rollover_start
                if self.store.instrument["contract_id"] != cid:
                    raise FeedError("rollover_start_contract_mismatch")
                start = max(start, roll)
                if self.seed_days:
                    # The seed ends where observation starts, on a CME session open
                    # so every timeframe bucket closes by it. A rolling start inside
                    # a session moves forward to the next open (never earlier). The
                    # store keeps that start so a refetch never precedes the seed.
                    if self.store.observation_start is None:
                        aligned = session_open_at_or_after(start)
                        if aligned < end:
                            self.store.observation_start = aligned
                        else:
                            self.store.seed_status = "no_session_open_in_window"
                    if self.store.observation_start is not None:
                        start = self.store.observation_start
                        if self.store.seed_status is None:
                            seed_end = start
        else:
            start = min(end - timedelta(minutes=5), max(self.store.bars) - MINUTE)
        rows = self.rest.retrieve_bars(contract_id=self.store.instrument["contract_id"],
                                       start_time=start, end_time=end)
        with self.lock:
            self.store.reconcile(rows, start=start, end=end, received=self.clock())
        if seed_end is not None:
            self._seed(seed_end)
        self.next_reconcile = self.mono() + 15

    def _seed(self, end):
        """One attempt per store. Failure leaves SNR warming from observed bars
        only (the unseeded behavior); it never blocks the live feed."""
        store, cid = self.store, self.store.instrument["contract_id"]
        try:
            start = session_open_days_before(end, self.seed_days)
            minutes = self.rest.retrieve_bars(contract_id=cid, start_time=start, end_time=end)
            native = {tf: self.rest.retrieve_native_bars(contract_id=cid, start_time=start, end_time=end,
                                                         unit=u, unit_number=n)
                      for tf, (u, n) in NATIVE_UNITS.items()}
            store.snr_seed = build_snr_seed(store.instrument, minutes, native, start, end,
                                            self.clock(), self.seed_max_bars, self.seed_closures)
            store.seed_status = "ready"
        except FeedError as exc:
            store.snr_seed, store.seed_status = None, (
                "rejected" if str(exc) in SEED_REJECTIONS else "unavailable")
        except Exception:
            store.snr_seed, store.seed_status = None, "unavailable"

    def _discover(self):
        instrument = active_instrument(self.rest.search_contracts(search_text="MNQ"))
        if self.store is None or self.store.instrument["contract_id"] != instrument["contract_id"]:
            self._close_hub()
            with self.lock:
                self.store = CandleStore(instrument, known_closed_gaps=self.known_closed_gaps)
                self.generation += 1
        self.next_discover = self.mono() + 300

    def _connect(self):
        self.connection = "reconnecting"
        self._discover()
        self._history(warmup=not self.store.bars)
        token = self.rest.authenticate()
        self.hub = self.factory(token)
        self.hub.subscribe(self.store.instrument["contract_id"])
        self.session_token = token
        self._history()
        self.connection, self.reason = "connected", "awaiting_market_events"

    def step(self):
        if self.closed or self.mono() < self.retry_at:
            return
        try:
            if not self.hub:
                self._connect()
            else:
                if self.rest.authenticate() != self.session_token:
                    self._close_hub()
                    self._connect()
                if self.mono() >= self.next_discover:
                    self._discover()
                    if not self.hub:
                        self._connect()
                if self.mono() >= self.next_reconcile:
                    self._history()
                event = self.hub.poll()
                if event:
                    with self.lock:
                        self.store.ingest(*event)
                    if self.store.last_trade:
                        self.failures = self.replacements = 0
                        self.reason = "streaming"
        except Exception as exc:
            # Never print raw provider/library exceptions or frame bodies.
            code = str(exc) if isinstance(exc, FeedError) and str(exc) in {
                "hub_logout", "market_data_replaced", "hub_rate_limited",
                "completed_prefix_changed", "active_contract_not_unique",
                "invalid_contract_metadata", "invalid_active_contract",
                "subscription_rejected", "history_capacity_requires_new_epoch",
                "rollover_start_contract_mismatch"} else "connection_or_data_error"
            self._close_hub()
            if code == "hub_logout":
                self.rest.invalidate()
            if code == "market_data_replaced":
                self.replacements += 1
            self.failures += 1
            self.connection, self.reason = "reconnecting", code
            delay = min(60, 2 ** min(self.failures, 6))
            if code == "hub_rate_limited" or getattr(exc, "status_code", None) == 429:
                delay = max(delay, 60)
            if self.replacements >= 3 or code in ("completed_prefix_changed", "history_capacity_requires_new_epoch",
                                                "rollover_start_contract_mismatch"):
                # Avoid fighting another client or silently replacing engine history.
                self.connection = "disconnected"
                self.retry_at = float("inf")
            else:
                self.retry_at = self.mono() + delay

    def view(self):
        """Detached read-only consumer bundle; gate engine on freshness == fresh."""
        with self.lock:
            if not self.store:
                return None
            as_of = self.clock()
            bars = self.store.completed(as_of)
            feed = self.store.health(as_of, connection=self.connection,
                                     max_receipt_age=self.receipt_age,
                                     max_completed_age=self.completed_age,
                                     minimum_bars=self.minimum_bars, bars=bars)
            return dict(generation=self.generation, as_of_utc=iso(as_of),
                        instrument=dict(self.store.instrument), feed=feed, completed=bars,
                        provisional=self.store.provisional(as_of),
                        snr_seed=self.store.snr_seed)

    def diagnostics(self):
        # No prices, market data payloads, IDs, user identity, tokens, URLs or errors.
        return dict(connection=self.connection, reason=self.reason, generation=self.generation,
                    failures=self.failures, quote_seen=bool(self.store and self.store.last_quote),
                    trade_seen=bool(self.store and self.store.last_trade),
                    completed_count=len(self.store.bars) if self.store else 0,
                    preview_checks=self.store.preview_checks if self.store else 0,
                    preview_differences=self.store.preview_differences if self.store else 0,
                    preview_field_differences=dict(self.store.preview_field_differences) if self.store else {},
                    boundary_late=self.store.boundary_late if self.store else 0,
                    preview_tie_order_differences=self.store.preview_tie_order_differences if self.store else 0,
                    preview_partial_minutes=self.store.preview_partial_minutes if self.store else 0,
                    quotes=self.store.quote_count if self.store else 0,
                    trades=self.store.trade_count if self.store else 0,
                    late=self.store.late if self.store else 0,
                    duplicates=self.store.duplicates if self.store else 0,
                    snr_seed=self.store.seed_status if self.store else None,
                    snr_seed_quality=(self.store.snr_seed["diagnostics"].copy()
                                      if self.store and self.store.snr_seed else None))


def local_manager(*, live, **settings):
    load_simple_env()
    credentials = credentials_from_environment()
    return ConnectionManager(ReadOnlyREST(username=credentials.username,
                                          api_key=credentials.api_key, live=live), **settings)
