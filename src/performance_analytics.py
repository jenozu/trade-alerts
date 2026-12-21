"""Read-only, cutoff-scoped analytics over TradingJournal (Live First v1.3).

Amounts are USD decimal strings. No provider access, strategy or coach logic.
"""
from __future__ import annotations

from collections import defaultdict, Counter
import json
from datetime import datetime, date, timedelta
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

from .trading_journal import CATEGORIES, OBSERVATIONS, calculate_metrics, instrument_metadata
from .session_storage import stamp
from .live_contracts import validate_candle

VERSION = "1.0.0"
ET = ZoneInfo("America/New_York")
MIN_SAMPLE = 20  # descriptive warning only, not a statistical test
ZERO = Decimal(0)
IDENTITY = ("contract_id", "contract_name", "rollover_id", "tick_size",
            "point_multiplier", "currency")
DIMENSIONS = ("trading_date", "time_of_day", "day_of_week", "direction",
              "family", "setup", "contract_quantity", "planned_risk",
              "holding_seconds", "confirmation_status", "snr_direction",
              "snr_alignment", "htf_context", "observation", "adherence",
              "account", "symbol", "session", "clock_session", "rule_adherence",
              "strategy_provider") + tuple(
                  "snr_direction_"+tf for tf in ("1m","5m","15m","30m","1h","4h"))


def dt(value):
    return datetime.fromisoformat(stamp(value))


def trading_date(value):
    local = dt(value).astimezone(ET)
    return (local.date() + timedelta(days=local.hour >= 18)).isoformat()


def clock_session(value):
    """Fixed ET clock bucket of the entry time. A label, not exchange calendar data."""
    local = dt(value).astimezone(ET)
    minute = local.hour * 60 + local.minute
    for end, name in ((180, "asia"), (480, "london"), (570, "premarket"), (630, "rth_open"),
                      (840, "rth_midday"), (960, "rth_afternoon"), (1080, "post_close")):
        if minute < end:
            return name
    return "asia"


def reward_risk(trade):
    """Planned reward:risk from the recorded plan, beside realized R when provable."""
    p, m = trade["plan"], trade["metrics"]
    first = trade["fills"][0]["executed_at"] if trade["fills"] else None
    timing = ("undated" if p["planned_at"] is None else
              "before_entry" if first is None or p["planned_at"] <= first else "after_entry")
    ratios = []
    if p["entry"] is not None and p["stop"] is not None:
        sign = 1 if trade["direction"] == "long" else -1
        risk = sign * (dec(p["entry"]) - dec(p["stop"]))
        if risk > 0:
            ratios = [r for r in (sign * (dec(t) - dec(p["entry"])) / risk for t in p["targets"]) if r > 0]
    return dict(plan_timing=timing,
                planned_first_target=out(min(ratios)) if ratios else None,
                planned_final_target=out(max(ratios)) if ratios else None,
                realized_gross_r=m["realized_gross_r"], realized_net_r=m["realized_net_r"])


def reward_risk_summary(rows):
    closed = [r for r in rows if r["metrics"]["status"] == "closed"]
    both = [r for r in closed if r["reward_risk"]["planned_first_target"] is not None
            and r["reward_risk"]["realized_gross_r"] is not None]
    return dict(comparable_count=len(both), closed_count=len(closed),
                planned_first_target=metric((r["reward_risk"]["planned_first_target"] for r in both), "mean"),
                planned_final_target=metric((r["reward_risk"]["planned_final_target"] for r in both), "mean"),
                realized_gross_r=metric((r["reward_risk"]["realized_gross_r"] for r in both), "mean"))


def rules_summary(rows):
    """Counts of the user's own rule answers. Unanswered is never counted as followed."""
    names = sorted({x["rule"] for r in rows for x in r["rules"]})
    by_rule = {}
    for name in names:
        answered = {state: [r for r in rows if any(x["rule"] == name and x["followed"] is state
                                                   for x in r["rules"])] for state in (True, False, None)}
        known = len(answered[True]) + len(answered[False])
        by_rule[name] = dict(followed=len(answered[True]), broken=len(answered[False]),
            unsure=len(answered[None]),
            follow_rate=out(Decimal(len(answered[True])) / known) if known else None,
            net_when_followed=outcomes(answered[True], "net_realized_usd"),
            net_when_broken=outcomes(answered[False], "net_realized_usd"))
    executed = [r for r in rows if r["metrics"]["entry_at"] is not None]
    return dict(reviewed_count=sum(bool(r["rules"]) for r in executed), sample_size=len(executed),
                by_rule=by_rule,
                net_all_followed=outcomes([r for r in executed
                    if r["dimensions"]["rule_adherence"] == "all_followed"], "net_realized_usd"),
                net_any_broken=outcomes([r for r in executed
                    if r["dimensions"]["rule_adherence"] == "rule_broken"], "net_realized_usd"))


def rule_adherence(rules):
    if any(r["followed"] is False for r in rules):
        return "rule_broken"
    if rules and all(r["followed"] is True for r in rules):
        return "all_followed"
    return None


def dec(value):
    return None if value is None else Decimal(str(value))


def out(value):
    return None if value is None else format(value, "f")


def metric(values, operation="sum"):
    """Never pass off known-subset totals as complete totals."""
    values = list(values)
    known = [dec(v) for v in values if v is not None]
    result = None
    if operation == "sum":
        result = sum(known, ZERO) if len(known) == len(values) else None
    elif known:
        result = sum(known, ZERO) / len(known)
    return dict(value=out(result), known_count=len(known), sample_size=len(values),
                known_sum=out(sum(known, ZERO)) if known else None)


def assessment(status, reason, refs=()):
    return dict(status=status, reason=reason, evidence_ids=list(refs))


def compare(condition, contemporaneous, reason, refs):
    if condition is None:
        return assessment("unavailable", reason, refs)
    if not contemporaneous:
        return assessment("possible_deviation" if condition else "unavailable",
                          reason + "; plan recorded retrospectively", refs)
    return assessment("confirmed_deviation" if condition else "consistent_with_plan",
                      reason, refs)


def decision_context(journal, trade, cutoff):
    """Only the explicitly associated, digest-verified original snapshot."""
    first = trade["fills"][0] if trade["fills"] else None
    if first is None:
        return None, None, None
    link = trade["decisions"].get(first["fill_id"], {})
    snapshot = journal.decision_snapshot(trade["trade_id"], first["fill_id"],
                                         cutoff_utc=cutoff)
    if snapshot is None:
        return None, None, None
    scenarios = [s for s in (snapshot["preferred_scenario"], snapshot["alternative_scenario"])
                 if s is not None and s["direction"] == trade["direction"]]
    # No explicit scenario ID in journal v1. Do not pick the preferred one
    # or assume that a direction match proves a user's intended setup.
    matches = [s for s in scenarios if trade["setup"] == s["family"]]
    return snapshot, matches[0] if len(matches) == 1 else None, link


def execution_quality(trade, records, snapshot, scenario):
    m, p = trade["metrics"], trade["plan"]
    fills = trade["fills"]
    first = fills[0] if fills else None
    timely = bool(first and p["planned_at"] and p["planned_at"] <= first["executed_at"]
                  and records[0]["recorded_at"] <= first["executed_at"])
    refs = [records[0]["record_id"]] + [f["fill_id"] for f in fills]
    peak = m["peak_position_quantity"] if first else None
    size = None if peak is None or p["quantity"] is None else peak > p["quantity"]
    planned = dec(m["initial_planned_risk_usd"])
    opening = dec(m["actual_opening_risk_at_original_stop_usd"])
    risk = None if planned is None or opening is None else opening > planned
    checks = {
        "position_size": compare(size, timely, "comparison of peak quantity with original planned quantity", refs),
        "opening_risk": compare(risk, timely, "comparison of opening risk at original stop with planned risk", refs),
    }
    for key in ("confirmation", "entry_zone", "invalidation"):
        checks[key] = assessment("unavailable", "no explicit scenario selection in journal")
    confirmation = None
    if scenario and first:
        sr = refs + [snapshot["snapshot_id"]]
        checklist = scenario["confirmations"]
        confirmation = ("outstanding" if any(c["status"] == "outstanding" for c in checklist)
                        else "completed" if checklist else None)
        zone = scenario["entry_zone"]
        conditions = {
            "confirmation": None if confirmation is None else confirmation == "outstanding",
            "entry_zone": None if zone is None else not (
                dec(zone["lower"]) <= dec(first["price"]) <= dec(zone["upper"])),
            "invalidation": scenario["state"] == "INVALIDATED",
        }
        for key, value in conditions.items():
            checks[key] = assessment("possible_deviation" if value else "unavailable",
                "associated matching-family snapshot only; scenario selection and "
                "state between decision and fill not established", sr)
    # An exit below a target (or above it for shorts) does not establish error.
    checks["early_exit"] = assessment("unavailable",
        "target prices alone do not specify required exit sequence or permitted discretion")
    checks["stop_adjustments"] = assessment("unavailable",
        "recorded changes are observations, not proof of an unjustified change",
        [s["record_id"] for s in trade["stops"]])
    statuses = [v["status"] for v in checks.values()]
    adherence = ("confirmed_deviation" if "confirmed_deviation" in statuses else
                 "possible_deviation" if "possible_deviation" in statuses else None)
    return dict(checks=checks, adherence=adherence, confirmation_status=confirmation,
                plan_recorded_before_entry=timely if first else None,
                planned_quantity=p["quantity"], peak_quantity=peak,
                planned_risk_usd=out(planned), opening_risk_usd=out(opening),
                stop_adjustments=trade["stops"],
                exit_reasons=[f["reason"] for f in fills
                              if f["side"] != ("buy" if trade["direction"] == "long" else "sell")])


def excursions(trade, candles, cutoff):
    """Conservative OHLC bounds, only a single entry and single full exit.

    Fully held bars establish lower bounds. Boundary bars can enlarge upper
    bounds, never establish an exact intrabar high/low or order of events.
    """
    result = dict(status="unavailable", reason=None, expected_bars=None,
                  observed_bars=0, mfe_points=None, mae_points=None,
                  mfe_usd=None, mae_usd=None, giveback_usd=None)
    fills = trade["fills"]
    if len(fills) != 2 or trade["metrics"]["status"] != "closed":
        return dict(result, reason="requires one entry and one full exit; scale-out excursions unsupported")
    entry, exit = fills
    start, end = dt(entry["executed_at"]), dt(exit["executed_at"])
    if end <= start:
        return dict(result, reason="holding interval cannot be resolved")
    base = start.replace(second=0, microsecond=0)
    expected = []
    while base < end:
        expected.append(base)
        base += timedelta(minutes=1)
        if len(expected) > 10080:
            return dict(result, reason="holding window exceeds seven-day review limit")
    # If exit exactly on boundary its execution price is still included.
    bars = {}
    for raw in candles:
        if any(raw["instrument"][k] != trade["instrument"][k] for k in IDENTITY):
            raise ValueError("excursion candle contract mismatch")
        c = validate_candle(raw, as_of=cutoff)
        if c["timeframe"] != "1m" or not c["completed"]:
            continue
        at = dt(c["open_utc"])
        if at not in expected:
            continue
        if at in bars and bars[at] != c:
            raise ValueError("conflicting candle versions")
        bars[at] = c
    result.update(expected_bars=len(expected), observed_bars=len(bars))
    if len(bars) != len(expected):
        return dict(result, reason="missing completed holding-window candles")
    sign = Decimal(1 if trade["direction"] == "long" else -1)
    px = dec(entry["price"])
    exit_move = sign*(dec(exit["price"])-px)
    lo_f, lo_a = max(ZERO, exit_move), max(ZERO, -exit_move)
    hi_f, hi_a = lo_f, lo_a
    for at in expected:
        c = bars[at]
        moves = [sign*(dec(c[k])-px) for k in ("high", "low")]
        hi_f, hi_a = max(hi_f, *moves), max(hi_a, *[-v for v in moves])
        if at > start and dt(c["close_utc"]) < end:
            lo_f, lo_a = max(lo_f, *moves), max(lo_a, *[-v for v in moves])
    multiplier = dec(trade["instrument"]["point_multiplier"])*entry["quantity"]
    def bounds(lo, hi, scale=Decimal(1)):
        return {"lower":out(lo*scale), "upper":out(hi*scale)}
    return dict(result, status="bounded_candle_estimate",
                reason="OHLC boundary uncertainty; no intrabar ordering or tick-level claim",
                mfe_points=bounds(lo_f,hi_f), mae_points=bounds(lo_a,hi_a),
                mfe_usd=bounds(lo_f,hi_f,multiplier), mae_usd=bounds(lo_a,hi_a,multiplier),
                giveback_usd=bounds(lo_f-exit_move,hi_f-exit_move,multiplier))


def overlapping_gap(storage, session_id, cutoff, start, end):
    def overlaps(a,b):
        return dt(a)<dt(end) and dt(b)>dt(start)
    if any(overlaps(g["last_known"],g["detected"])
           for g in storage.gaps_at(session_id,cutoff)):
        return True
    # Producer gaps are feed events rather than restart gap table rows.
    for event in storage.events_at(session_id,cutoff,kinds=("feed",)):
        try:
            message=json.loads(event["details"]["message"])
        except (ValueError,TypeError):
            continue
        if isinstance(message,dict) and message.get("type")=="recording_gap":
            if overlaps(message["start_utc"],message["detected_utc"]):
                return True
    return False


def realized_events(trade):
    """Incremental exit results from the authoritative FIFO calculator.

    A prior unknown allocated fee makes subsequent net increments unknown;
    gross remains available. Entry costs allocated only when lots close.
    """
    previous_gross, previous_net = ZERO, ZERO
    events = []
    entry_side = "buy" if trade["direction"] == "long" else "sell"
    for n, f in enumerate(trade["fills"], 1):
        if f["side"] == entry_side:
            continue
        m = calculate_metrics(dict(trade, fills=trade["fills"][:n]))
        g, net = dec(m["gross_realized_usd"]), dec(m["net_realized_usd"])
        events.append(dict(trade_id=trade["trade_id"], fill_id=f["fill_id"],
                           at=f["executed_at"], trading_date=trading_date(f["executed_at"]),
                           gross=out(g-previous_gross),
                           net=out(net-previous_net) if net is not None and previous_net is not None else None))
        previous_gross, previous_net = g, net
    return events


def equity(events, key):
    # Simultaneous exits have no authoritative cross-trade ordering. Group
    # their increments atomically rather than invent an intermediate drawdown.
    groups = defaultdict(list)
    for e in events:
        groups[e["at"]].append(dec(e[key]))
    total = peak = drawdown = ZERO
    points = []
    complete = True
    for at, values in sorted(groups.items()):
        complete = complete and all(v is not None for v in values)
        if complete:
            total += sum(values, ZERO)
            peak = max(peak,total)
            drawdown = max(drawdown,peak-total)
        points.append(dict(at=at, realized_pnl_usd=out(total) if complete else None,
                           drawdown_usd=out(peak-total) if complete else None,
                           fill_count=len(values)))
    return dict(points=points, maximum_drawdown_usd=out(drawdown) if complete else None,
                cumulative_usd=out(total) if complete else None,
                sample_size=len(events), known_count=sum(e[key] is not None for e in events))


def outcomes(rows, key):
    closed = [r for r in rows if r["metrics"]["status"] == "closed"]
    vals = [dec(r["metrics"][key]) for r in closed]
    known = [v for v in vals if v is not None]
    wins, losses = [v for v in known if v > 0], [v for v in known if v < 0]
    n = len(known)
    # Streaks break on unknown/breakeven or ambiguous simultaneous exits.
    by_time = defaultdict(list)
    for r,v in zip(closed,vals):
        by_time[r["metrics"]["exit_at"]].append(v)
    w = l = mw = ml = 0
    for _, group in sorted(by_time.items()):
        v = group[0] if len(group)==1 else None
        w = w+1 if v is not None and v>0 else 0
        l = l+1 if v is not None and v<0 else 0
        mw,ml = max(mw,w),max(ml,l)
    return dict(sample_size=len(closed), known_count=n, wins=len(wins), losses=len(losses),
                breakeven=n-len(wins)-len(losses),
                win_rate=out(Decimal(len(wins))/n) if n else None,
                average_win=metric(wins,"mean"), average_loss=metric(losses,"mean"),
                profit_factor=out(sum(wins,ZERO)/-sum(losses,ZERO)) if losses else None,
                expectancy=metric(vals,"mean"),
                observed_max_win_streak=mw if n else None,
                observed_max_loss_streak=ml if n else None,
                streak_complete=n==len(closed) and all(len(g)==1 for g in by_time.values()),
                small_sample=n<MIN_SAMPLE)


def summarize(rows, events=None, fills=None):
    events = [e for r in rows for e in r["realized_events"]] if events is None else events
    fills = [f for r in rows for f in r["execution_costs"]] if fills is None else fills
    closed = [r for r in rows if r["metrics"]["status"]=="closed"]
    executed = [r for r in rows if r["metrics"]["entry_at"] is not None]
    return dict(trade_count=len(executed), journal_record_count=len(rows),
        closed_count=len(closed), open_count=len(executed)-len(closed),
        realized_exit_count=len(events),
        gross=metric(e["gross"] for e in events), net=metric(e["net"] for e in events),
        commissions=metric(f["commission"] for f in fills), fees=metric(f["fees"] for f in fills),
        planned_risk=metric(r["metrics"]["initial_planned_risk_usd"] for r in executed),
        total_gross_r=metric(r["metrics"]["realized_gross_r"] for r in closed),
        total_net_r=metric(r["metrics"]["realized_net_r"] for r in closed),
        average_gross_r=metric((r["metrics"]["realized_gross_r"] for r in closed),"mean"),
        average_net_r=metric((r["metrics"]["realized_net_r"] for r in closed),"mean"),
        holding_seconds=metric((r["metrics"]["holding_seconds"] for r in closed),"mean"),
        peak_quantity=metric((r["metrics"]["peak_position_quantity"] for r in executed),"mean"),
        opening_risk=metric((r["metrics"]["actual_opening_risk_at_original_stop_usd"] for r in executed),"mean"),
        gross_outcomes=outcomes(rows,"gross_realized_usd"), net_outcomes=outcomes(rows,"net_realized_usd"),
        gross_equity=equity(events,"gross"), net_equity=equity(events,"net"),
        observed_entry_days=len({r["dimensions"]["trading_date"] for r in executed}),
        execution_checks={k:dict(Counter(r["execution"]["checks"][k]["status"] for r in executed))
                          for k in ("position_size","opening_risk","confirmation","entry_zone",
                                    "invalidation","early_exit","stop_adjustments")},
        observations=behavior(rows),
        execution_consistency=execution_summary(executed), small_sample=len(closed)<MIN_SAMPLE,
        rules=rules_summary(rows), reward_risk=reward_risk_summary(rows))



def execution_summary(rows):
    def rate(values):
        values=list(values)
        known=[v for v in values if v is not None]
        return dict(value=out(Decimal(sum(known))/len(known)) if known else None,
                    known_count=len(known),sample_size=len(values))
    def assessed(row,key):
        status=row["execution"]["checks"][key]["status"]
        return True if status=="consistent_with_plan" else False if status=="confirmed_deviation" else None
    def confirmation(row):
        value=row["execution"]["confirmation_status"]
        return None if value is None else value=="completed"
    # Reentry is descriptive only: another recorded trade in the same entry
    # trading date, contract, direction and explicitly supplied setup.
    known_keys=Counter((r["dimensions"]["trading_date"],r["instrument"]["contract_id"],
                        r["dimensions"]["direction"],r["dimensions"]["setup"])
                       for r in rows if r["dimensions"]["setup"] is not None)
    by_adherence={}
    for status in ("confirmed_deviation","possible_deviation",None):
        group=[r for r in rows if r["execution"]["adherence"]==status]
        by_adherence[status or "unavailable"]=outcomes(group,"net_realized_usd")
    reported=[r for r in rows if r["user_reported_followed_plan"]]
    return dict(size_within_plan=rate(assessed(r,"position_size") for r in rows),
                opening_risk_within_plan=rate(assessed(r,"opening_risk") for r in rows),
                associated_checklist_completed=rate(confirmation(r) for r in rows),
                confirmed_deviation_count=sum(r["execution"]["adherence"]=="confirmed_deviation" for r in rows),
                possible_deviation_count=sum(r["execution"]["adherence"]=="possible_deviation" for r in rows),
                user_reported_followed_plan_count=len(reported),
                user_note_coverage=sum(r["has_user_note"] for r in rows),
                sample_size=len(rows),
                net_by_adherence=by_adherence,
                net_when_user_reports_followed_plan=outcomes(reported,"net_realized_usd"),
                additional_same_setup_entries=sum(max(n-1,0) for n in known_keys.values()),
                setup_coverage=sum(known_keys.values()),
                stop_adjustment_count=sum(len(r["execution"]["stop_adjustments"]) for r in rows))


def behavior(rows):
    # Count unique trades with a tag, plus number of separate notes with tag.
    output = {}
    for tag in OBSERVATIONS:
        tagged = [r for r in rows if tag in r["dimensions"]["observation"]]
        closed = [r for r in tagged if r["metrics"]["status"]=="closed"]
        output[tag] = dict(trade_count=len(tagged), sample_size=len(rows),
            notes_with_tag=sum(r["observation_counts"].get(tag,0) for r in tagged),
            observed_note_coverage=sum(r["has_user_note"] for r in rows),
            net_outcomes=outcomes(closed,"net_realized_usd"),
            gross_outcomes=outcomes(closed,"gross_realized_usd"))
    return output


class PerformanceAnalytics:
    def __init__(self, journal):
        self.journal = journal

    def rows(self, *, category, cutoff_utc):
        if category not in CATEGORIES:
            raise ValueError("explicit journal category required")
        cutoff = stamp(cutoff_utc)
        result = []
        with localcontext() as ctx:
            ctx.prec = 34
            # Hold the same recorder mutex across all reads for a consistent projection.
            with self.journal.storage._mutex:
                for trade in self.journal.list(category=category, cutoff_utc=cutoff):
                    instrument_metadata(trade["instrument"], category)
                    tid = trade["trade_id"]
                    records = self.journal.history(tid,cutoff_utc=cutoff)
                    m = trade["metrics"]
                    if any(f["executed_at"] > cutoff for f in trade["fills"]):
                        raise ValueError("execution after report cutoff")
                    snapshot,scenario,link = decision_context(self.journal,trade,cutoff)
                    quality = execution_quality(trade,records,snapshot,scenario)
                    counts = Counter(tag for n in trade["notes"] if n["origin"]=="user_supplied"
                                     for tag in set(n["observations"]))
                    notes = [n for n in trade["notes"] if n["origin"]=="user_supplied"]
                    # Latest explicit setup wins, whether it came from a note or an edit.
                    setup = None
                    for rec in records:
                        data = rec["data"]
                        if rec["kind"] == "create":
                            setup = data["setup"]
                        elif rec["kind"] == "note" and data.get("setup") is not None:
                            setup = data["setup"]
                        elif rec["kind"] == "amend" and "setup" in data["changes"]:
                            setup = data["changes"]["setup"]
                    rules = trade["review"]["rules"] if trade["review"] else []
                    start = m["entry_at"]
                    day = trading_date(start) if start else None
                    snr = {tf: (s["snr"]["direction"] if s["snr"]["completed"] is True
                                and s["snr"]["availability"]=="available" else None)
                           for tf,s in snapshot["timeframes"].items()} if snapshot else {}
                    dims = dict(trading_date=day, time_of_day=dt(start).astimezone(ET).strftime("%H:00")
                                if start else None,
                                day_of_week=date.fromisoformat(day).strftime("%A") if day else None,
                                direction=trade["direction"], family=(scenario["family"] if scenario else trade["setup"]
                                        if trade["setup"] in ("reversal","continuation") else None),
                                setup=setup, contract_quantity=m["peak_position_quantity"] if start else None,
                                planned_risk=m["initial_planned_risk_usd"], holding_seconds=m["holding_seconds"],
                                confirmation_status=quality["confirmation_status"],
                                snr_direction=snr.get("1m"), snr_alignment=snapshot["alignment"] if snapshot else None,
                                htf_context=snapshot["htf_context"] if snapshot else None,
                                observation=sorted(counts), adherence=quality["adherence"],
                                account=trade["account"], symbol=trade["instrument"]["symbol"],
                                session=trade["context"].get("session"),
                                clock_session=clock_session(start) if start else None,
                                rule_adherence=rule_adherence(rules),
                                strategy_provider=(trade["strategy_context"] or {}).get("provider"))
                    dims.update({"snr_direction_"+tf:snr.get(tf)
                                 for tf in ("1m","5m","15m","30m","1h","4h")})
                    candles = []
                    if link and m["status"]=="closed":
                        candles = self.journal.storage.candles_at(link["session_id"],cutoff,timeframe="1m")
                    exc = excursions(trade,candles,cutoff)
                    if link and m["status"]=="closed" and overlapping_gap(
                        self.journal.storage,link["session_id"],cutoff,m["entry_at"],m["exit_at"]):
                        exc = excursions(trade,[],cutoff)
                        exc["reason"]="recorded gap overlaps holding window"
                    result.append(dict(trade_id=tid, category=category, instrument=trade["instrument"],
                        dimensions=dims, metrics=m, execution=quality, excursion=exc,
                        decision_snapshot_id=snapshot["snapshot_id"] if snapshot else None,
                        decision_snr_directions=snr, decision_reference=link,
                        observation_counts=dict(counts), has_user_note=bool(notes),
                        user_reported_followed_plan="followed_plan" in counts,
                        user_observations=[dict(record_id=rec["record_id"], tags=rec["data"]["observations"])
                                           for rec in records if rec["kind"]=="note"],
                        observation_record_ids=[rec["record_id"] for rec in records if rec["kind"]=="note"],
                        realized_events=realized_events(trade),
                        rules=rules, reward_risk=reward_risk(trade),
                        execution_costs=[dict(at=f["executed_at"],commission=f["commission"],fees=f["fees"])
                                         for f in trade["fills"]]))
        return result

    def report(self, *, category, cutoff_utc, filters=None, group_by=None):
        with localcontext() as ctx:
            ctx.prec=34
            rows = self.rows(category=category,cutoff_utc=cutoff_utc)
            rows = select(rows,filters or {})
            groups = []
            if group_by is not None:
                if group_by not in DIMENSIONS:
                    raise ValueError("unknown grouping dimension")
                buckets = defaultdict(list)
                for r in rows:
                    v = r["dimensions"][group_by]
                    keys = (v or [None]) if group_by=="observation" else [v]
                    for key in keys:
                        buckets[key].append(r)
                groups = [dict(key=k,summary=summarize(v)) for k,v in
                          sorted(buckets.items(),key=lambda p:(p[0] is not None,str(p[0])))]
            return dict(schema_version=VERSION, category=category, cutoff_utc=stamp(cutoff_utc),
                        summary=summarize(rows), rows=rows, groups=groups,
                        limitations=list(LIMITATIONS))

    def longitudinal(self, *, category, cutoff_utc, period="day", filters=None):
        if period not in ("day","week","month"):
            raise ValueError("period must be day, week or month")
        with localcontext() as ctx:
            ctx.prec=34
            rows=select(self.rows(category=category,cutoff_utc=cutoff_utc),filters or {})
            cohorts,events,costs=defaultdict(list),defaultdict(list),defaultdict(list)
            exits=defaultdict(list)
            for row in rows:
                day=row["dimensions"]["trading_date"]
                if day:
                    cohorts[period_key(day,period)].append(row)
                if row["metrics"]["exit_at"]:
                    exits[period_key(trading_date(row["metrics"]["exit_at"]),period)].append(row)
                for e in row["realized_events"]:
                    events[period_key(e["trading_date"],period)].append(e)
                for f in row["execution_costs"]:
                    costs[period_key(trading_date(f["at"]),period)].append(f)
            periods=[]
            for key in sorted(set(cohorts)|set(events)|set(costs)|set(exits)):
                cohort=cohorts[key]
                completed=exits[key]
                s=summarize(cohort,events[key],costs[key])
                s["closed_in_period"]=len(completed)
                s["closed_in_period_outcomes"]={k:outcomes(completed,k+"_realized_usd")
                                                for k in ("gross","net")}
                s["closed_in_period_total_net_r"]=metric(r["metrics"]["realized_net_r"] for r in completed)
                s["closed_in_period_total_gross_r"]=metric(r["metrics"]["realized_gross_r"] for r in completed)
                s["closed_in_period_average_net_r"]=metric(
                    (r["metrics"]["realized_net_r"] for r in completed),"mean")
                ranked=[r for r in completed if r["metrics"]["net_realized_usd"] is not None]
                ranked.sort(key=lambda r:(dec(r["metrics"]["net_realized_usd"]),r["trade_id"]))
                assessed_rows=[r for r in cohort if any(v["status"] in ("consistent_with_plan","confirmed_deviation")
                    for v in r["execution"]["checks"].values())]
                def deviation_count(r):
                    return sum(v["status"]=="confirmed_deviation" for v in r["execution"]["checks"].values())
                # Compare only equal coverage of the two quantitative plan checks.
                fully_assessed=[r for r in assessed_rows if all(r["execution"]["checks"][k]["status"] in
                    ("consistent_with_plan","confirmed_deviation") for k in ("position_size","opening_risk"))]
                ranked_quality=sorted(fully_assessed,key=lambda r:(deviation_count(r),r["trade_id"]))
                periods.append(dict(period=key,summary=s,
                    best_execution_id=ranked_quality[0]["trade_id"] if ranked_quality else None,
                    worst_execution_id=ranked_quality[-1]["trade_id"] if ranked_quality else None,
                    execution_ranking_metric="confirmed deviations across size and opening risk only; ties by trade ID",
                    execution_ranking_coverage=len(fully_assessed),
                    user_observations=[dict(trade_id=r["trade_id"],observations=r["user_observations"])
                                       for r in cohort if r["user_observations"]],
                    best_net_trade_id=ranked[-1]["trade_id"] if ranked else None,
                    worst_net_trade_id=ranked[0]["trade_id"] if ranked else None,
                    ranking_metric="closed trade net P&L, not execution quality",
                    documented_deviations=[dict(trade_id=r["trade_id"],assessment=r["execution"])
                        for r in cohort if r["execution"]["adherence"] is not None],
                    missing_information=[dict(trade_id=r["trade_id"],unknown_metrics=[
                        k for k,v in r["metrics"].items() if v is None],
                        unavailable_checks=[k for k,v in r["execution"]["checks"].items()
                                            if v["status"]=="unavailable"],
                        excursion_reason=r["excursion"]["reason"]) for r in cohort]))
            return dict(schema_version=VERSION,category=category,cutoff_utc=stamp(cutoff_utc),
                        period=period,periods=periods,unexecuted_count=sum(
                            r["metrics"]["status"]=="unexecuted" for r in rows),
                        limitations=list(LIMITATIONS))


def period_key(day,period):
    d=date.fromisoformat(day)
    if period=="week":
        return (d-timedelta(days=d.weekday())).isoformat()
    if period=="month":
        return d.strftime("%Y-%m")
    return day


def select(rows, filters):
    valid=set(DIMENSIONS)|{"date_from","date_to","holding_min","holding_max","risk_min","risk_max"}
    if set(filters)-valid:
        raise ValueError("unknown filter")
    def matches(row):
        dims=row["dimensions"]
        for key,value in filters.items():
            if key=="date_from" or key=="date_to":
                bound=date.fromisoformat(value).isoformat()
                day=dims["trading_date"]
                if day is None or (day<bound if key=="date_from" else day>bound):
                    return False
            elif key in ("holding_min","holding_max","risk_min","risk_max"):
                actual=dec(dims["holding_seconds" if key.startswith("holding") else "planned_risk"])
                if actual is None or (actual<dec(value) if key.endswith("min") else actual>dec(value)):
                    return False
            elif key=="observation":
                if value not in dims[key]:
                    return False
            elif dims[key]!=value:
                return False
        return True
    return [r for r in rows if matches(r)]


LIMITATIONS = [
    "Journal only; legacy storage manual/practice events excluded. Reports describe recorded trades, not account completeness.",
    "Dates use 18:00 ET rollover, no holiday calendar. Filters use entry date; period cash flow uses exit date, costs use fill date.",
    "Closed-trade outcome statistics use known subsets and explicit coverage; no losses implies undefined profit factor.",
    "Equity is cumulative realized change from zero, not account balance; simultaneous exits grouped, unknown net blocks subsequent net curve.",
    "Entry cohorts may finish in later periods; outcomes use report cutoff, not historical end of each cohort period.",
    "Scenario selection is not explicit in journal v1; snapshot associations do not prove what the trader saw or intended.",
    "Recorded alignment is supplied by the snapshot producer, not recalculated or independently verified for completed bars.",
    "Retrospective plans and self-reported tags are not verified contemporaneous behaviour. No causal or psychological inference.",
    "No claim of plan adherence from absence of evidence; no statistical significance or profitability optimization.",
    "Excursions only for single entry/full exit with complete associated 1m holding-window bars; OHLC bounds not exact execution sequence.",
    "Small-sample flag below 20 known observations is descriptive, not a significance threshold.",
]
