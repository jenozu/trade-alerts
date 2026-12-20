"""Offline C04-C07 synthetic setup monitor. This module does not authorize entries."""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, time
from zoneinfo import ZoneInfo

SEQUENCES = {
    "reversal": ("ARMED", "LIQUIDITY_REACHED", "SWEEP_CONFIRMED",
                 "DISPLACEMENT_CONFIRMED", "MSS_CONFIRMED", "WAIT_RETEST",
                 "RETEST_HOLDS", "ENTRY_VALID"),
    "continuation": ("ARMED", "LEVEL_REACHED", "DISPLACEMENT_BREAK",
                     "ACCEPTANCE", "WAIT_RETEST", "RETEST_HOLDS",
                     "MICRO_BOS", "ENTRY_VALID"),
}
ET = ZoneInfo("America/New_York")
TERMINAL = frozenset(("INVALIDATED", "EXPIRED", "MISSED", "NO_ANALYSIS"))


def parse_ts(value):
    instant = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("timezone-aware timestamp required")
    return instant


@dataclass
class PracticeMonitor:
    scenario_id: str
    family: str
    direction: str
    contract: str = "SYNTH:MNQ:DEMO"
    state: str = "ARMED"
    last_at: str | None = None
    last_bar_at: str | None = None
    events: list = field(default_factory=list)
    seen: set = field(default_factory=set)

    def __post_init__(self):
        if not self.scenario_id or self.family not in SEQUENCES or self.direction not in ("long", "short"):
            raise ValueError("valid identity, family and direction required")
        if self.contract != "SYNTH:MNQ:DEMO":
            raise ValueError("only the exact offline MNQ synthetic contract is supported")

    def snapshot(self):
        seq = SEQUENCES[self.family]
        index = seq.index(self.state) if self.state in seq else None
        return {
            "scenario_id": self.scenario_id, "contract": self.contract,
            "family": self.family, "direction": self.direction, "state": self.state,
            "label": "STAND_DOWN" if self.state in TERMINAL else "HOLD_OFF",
            "entry_eligible": False, "entry_activation": False, "practice_only": True,
            "progress": None if index is None else f"{index}/{len(seq)-1}",
            "next_confirmation": None if index is None or index == len(seq)-1 else seq[index+1],
            "last_at": self.last_at, "events": list(self.events),
            "withheld": ["C01 R1-R4 full qualification", "provider transport",
                         "external notifications", "order execution"],
        }

    def emit(self, kind, stamp, reason):
        key = f"{self.scenario_id}:{kind}:{self.state}:{reason}"
        if key not in self.seen:
            self.seen.add(key)
            self.events.append({"kind": kind, "as_of": stamp, "state": self.state,
                                "reason": reason, "sink": "local_memory", "executed": False})
        return self.snapshot()

    def terminal(self, state, stamp, reason):
        self.state = state
        return self.emit("terminal", stamp, reason)

    def consume(self, observation):
        at = parse_ts(observation.get("as_of"))
        stamp = at.isoformat()
        if self.last_at and at <= parse_ts(self.last_at):
            return self.snapshot()
        self.last_at = stamp
        if self.state in TERMINAL or self.state == "ENTRY_VALID":
            return self.snapshot()
        bar_time = observation.get("bar_available_at")
        if not isinstance(bar_time, str):
            return self.emit("suppressed", stamp, "missing_bar_receipt")
        bar_at = parse_ts(bar_time)
        if bar_at > at:
            return self.emit("suppressed", stamp, "future_bar")
        if self.last_bar_at and bar_at <= parse_ts(self.last_bar_at):
            return self.emit("suppressed", stamp, "reused_bar")
        self.last_bar_at = bar_at.isoformat()
        if observation.get("contract") != self.contract:
            return self.terminal("NO_ANALYSIS", stamp, "contract_mismatch")
        if observation.get("fresh") is not True or observation.get("completed") is not True:
            return self.emit("suppressed", stamp, "stale_or_provisional")
        clock = at.astimezone(ET).time().replace(tzinfo=None)
        if clock >= time(10, 30):
            return self.terminal("EXPIRED", stamp, "entry_window_ended")
        if clock < time(9, 30):
            return self.emit("suppressed", stamp, "before_entry_window")
        if observation.get("invalidated") is True:
            return self.terminal("INVALIDATED", stamp, "independent_invalidation")
        if observation.get("missed") is True:
            return self.terminal("MISSED", stamp, "no_chasing")
        expected = SEQUENCES[self.family][SEQUENCES[self.family].index(self.state)+1]
        if (observation.get("evidence_complete") is True
                and observation.get("evidence_provenance") == "validated_synthetic_fixture"
                and observation.get("evidence_available_at") == bar_time
                and observation.get("evidence") == expected):
            self.state = expected
            if expected == "ENTRY_VALID":
                return self.emit("sequence_complete_entry_withheld", stamp, "R1-R4_not_approved")
            return self.emit("transition", stamp, expected)
        return self.snapshot()


def demo_trace(family="continuation", direction="long"):
    monitor = PracticeMonitor(f"practice-{family}-{direction}", family, direction)
    states = [monitor.snapshot()]
    for minute, evidence in enumerate(SEQUENCES[family][1:], start=30):
        stamp = f"2026-12-18T09:{minute:02d}:00-05:00"
        states.append(monitor.consume({
            "as_of": stamp, "bar_available_at": stamp, "evidence_available_at": stamp,
            "contract": monitor.contract, "fresh": True, "completed": True,
            "evidence_complete": True, "evidence_provenance": "validated_synthetic_fixture",
            "evidence": evidence,
        }))
    return states


if __name__ == "__main__":
    import json
    for family in SEQUENCES:
        print(json.dumps({"family": family, "trace": [
            {"state": x["state"], "label": x["label"], "entry_eligible": x["entry_eligible"]}
            for x in demo_trace(family)]}, indent=2))
