"""Synthetic-only causal replay over immutable SessionStorage publications.

A replay cursor is (UTC availability, storage event sequence), not bar time.
The dashboard must only consume view()/review(), not the backing store.
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta
from math import isfinite

from .live_contracts import TIMEFRAMES, same_metadata
from .session_storage import stamp, now

MODES = ("blind", "guided", "review")
MARKET = ("candle", "feed", "restart", "rollover")
ANALYSIS = ("snapshot", "revision")


class ReplayError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise ReplayError(message)


class MarketReplay:
    """Caller-driven virtual clock; no threads, sleep, network or wall-clock fills."""

    @staticmethod
    def sessions(storage):
        return [s for s in storage.sessions_at(now())
                if s["instrument"]["data_source"] == "synthetic"]

    def __init__(self, storage, session_id, *, start=None, mode="blind", timeframe="1m"):
        self.storage = storage
        candidates = self.sessions(storage)
        self.session = next((s for s in candidates if s["session_id"] == session_id), None)
        require(self.session is not None, "unknown or non-synthetic session")
        self.session_id = session_id
        self.instrument = self.session["instrument"]
        self.opened = self.session["opened_at"]
        self._events = storage.events_at(session_id, now())
        require(all(same_metadata(e["instrument"], self.instrument) for e in self._events),
                "mixed contract replay")
        self._keys = [(stamp(e["available_at_utc"]), e["sequence"]) for e in self._events]
        self._last_sequence = self._keys[-1][1] if self._keys else 0
        self.end = self._keys[-1][0] if self._keys else self.opened
        self.mode = "blind"
        self.timeframe = "1m"
        self.playing = False
        self.speed = 1.0
        self.revealed = False
        self.assisted = False
        self._future_seen = False
        self._callback = None
        self.set_mode(mode)
        self.set_timeframe(timeframe)
        self.start = stamp(start) if start is not None else self.opened
        require(self.opened <= self.start <= self.end, "start outside recording")
        self.cursor = self.start
        self.sequence = self._sequence_at(self.start)

    def _sequence_at(self, at):
        n = bisect_right(self._keys, (at, self._last_sequence))
        return self._keys[n-1][1] if n else 0

    def set_mode(self, mode):
        require(mode in MODES, "invalid replay mode")
        self.mode = mode
        self.revealed = False
        if mode != "blind":
            self.assisted = True

    def set_timeframe(self, timeframe):
        require(timeframe in TIMEFRAMES, "invalid timeframe")
        self.timeframe = timeframe

    def set_speed(self, speed):
        require(type(speed) in (float, int) and isfinite(speed) and 0 < speed <= 1000,
                "speed must be finite and between 0 and 1000")
        self.speed = float(speed)

    def play(self):
        self.playing = self.cursor < self.end or self.sequence < self._last_sequence

    def pause(self):
        self.playing = False

    def reveal_analysis(self):
        self.revealed = self.assisted = True
        return self.view()

    def _move(self, at, seq):
        old = (self.cursor, self.sequence)
        new = (at, seq)
        if self._callback is not None:
            self._callback(old, new)
        self.cursor, self.sequence = new
        if new < old:
            self.revealed = False
        if new == (self.end, self._last_sequence):
            self.pause()
        return self.view()

    def seek(self, at, *, through_sequence=None):
        self.pause()
        at = stamp(at)
        require(self.opened <= at <= self.end, "seek outside recording")
        seq = self._sequence_at(at) if through_sequence is None else through_sequence
        require(type(seq) is int and 0 <= seq <= self._sequence_at(at),
                "sequence unavailable at cursor")
        require(seq == 0 or any(k[1] == seq for k in self._keys), "unknown event sequence")
        prior = bisect_right(self._keys, (at, -1))
        require(seq >= (self._keys[prior-1][1] if prior else 0),
                "sequence cannot omit events strictly before cursor time")
        return self._move(at, seq)

    def reset(self):
        return self.seek(self.start)

    def _after(self, old, new):
        return [e for e, key in zip(self._events, self._keys) if old < key <= new]

    def step_event(self):
        self.pause()
        allowed = MARKET + (ANALYSIS if self.mode != "blind" or self.revealed else ())
        for e, key in zip(self._events, self._keys):
            if key > (self.cursor, self.sequence) and (
                e["kind"] in allowed or self._terminal(e)
            ):
                return self._move(*key)
        return self._move(self.end, self._last_sequence)

    def step_candle(self):
        self.pause()
        seen = {stamp(c["open_utc"]) for c in self._candles(self.timeframe) if c["completed"]}
        for e, key in zip(self._events, self._keys):
            if key <= (self.cursor, self.sequence) or e["kind"] != "candle":
                continue
            c = e["details"]["candle"]
            if c["timeframe"] == self.timeframe and c["completed"] and stamp(c["open_utc"]) not in seen:
                return self._move(*key)
        return self._move(self.end, self._last_sequence)

    def advance(self, elapsed_seconds):
        require(type(elapsed_seconds) in (int, float) and isfinite(elapsed_seconds)
                and elapsed_seconds >= 0, "invalid elapsed seconds")
        if not self.playing or elapsed_seconds == 0:
            return self.view()
        remaining = (datetime.fromisoformat(self.end)-datetime.fromisoformat(self.cursor)).total_seconds()
        at = stamp((datetime.fromisoformat(self.cursor) + timedelta(
            seconds=min(remaining, elapsed_seconds*self.speed))).isoformat())
        return self._move(at, self._sequence_at(at))

    def _candles(self, timeframe):
        return self.storage.candles_at(self.session_id, self.cursor, timeframe=timeframe,
                                      through_sequence=self.sequence)

    @staticmethod
    def _terminal(e):
        return e["kind"] == "rollover" or (e["kind"] == "observation"
                and e["details"].get("message") == "session_end")

    def _visible_events(self):
        return self.storage.events_at(self.session_id, self.cursor, through_sequence=self.sequence)

    def _snapshot(self):
        return self.storage.latest_snapshot_at(self.session_id, self.cursor,
                                               through_sequence=self.sequence)

    def view(self):
        candles = self._candles(self.timeframe)
        events = self._visible_events()
        gaps = self.storage.gaps_at(self.session_id, self.cursor, through_sequence=self.sequence)
        # Feed payloads are opaque producer text: never send them to a blind client.
        interruptions = [{"available_at_utc": e["available_at_utc"], "kind": e["kind"]}
                         for e in events if e["kind"] in ("feed", "restart")]
        missing = []
        completed = [c for c in candles if c["completed"]]
        for a, b in zip(completed, completed[1:]):
            if stamp(a["close_utc"]) < stamp(b["open_utc"]):
                missing.append([a["close_utc"], b["open_utc"]])
        show = self.mode != "blind" or self.revealed
        return dict(session_id=self.session_id, instrument=self.instrument.copy(),
                    cursor_utc=self.cursor, through_sequence=self.sequence,
                    mode=self.mode, timeframe=self.timeframe, playing=self.playing,
                    speed=self.speed, candles=candles, missing_intervals=missing,
                    feed_interruptions=interruptions,
                    recovery_gaps=[{"last_known": g["last_known"], "detected": g["detected"]}
                                   for g in gaps],
                    analysis=self._snapshot() if show else None,
                    assisted=self.assisted, hindsight_exposed=self._future_seen,
                    terminal=any(self._terminal(e) for e in events),
                    data_exhausted=(self.cursor, self.sequence) == (self.end, self._last_sequence))

    def review(self, *, reveal_future=False, reveal_actual=False):
        require(self.mode == "review", "session review mode required")
        require(type(reveal_future) is bool and type(reveal_actual) is bool, "explicit reveal required")
        if reveal_future or reveal_actual:
            self._future_seen = True
        result = {"decision_time": self.view(), "hindsight": None, "actual": None}
        if reveal_future:
            result["hindsight"] = {
                "label": "SUBSEQUENT EVIDENCE — NOT KNOWN AT CURSOR",
                "candles": self.storage.candles_at(self.session_id, self.end,
                    timeframe=self.timeframe, through_sequence=self._last_sequence),
                "snapshots": self.storage.snapshots_at(self.session_id, self.end,
                    through_sequence=self._last_sequence)}
        if reveal_actual:
            # Synthetic sessions cannot have actual TradingJournal executions.
            # Legacy actual events are explicit and never returned in view().
            result["actual"] = {"label": "EXPLICIT HISTORICAL EXECUTIONS",
                "events": self.storage.trades_at(self.session_id,
                    self.end if reveal_future else self.cursor, practice=False,
                    through_sequence=self._last_sequence if reveal_future else self.sequence)}
        return result
