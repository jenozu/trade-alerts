"""Deterministic contextual education and constrained provider-independent presentation.

No detection, prediction, strategy changes or untrusted provider prose.
"""
from __future__ import annotations
from copy import deepcopy

from .session_storage import stamp

CONCEPTS = ("structure","sweep","displacement","choch","bos","fvg","retest",
            "confirmation","htf","snr","invalidation")
ALIASES = {
    "structure": "structure", "market_structure": "structure",
    "liquidity_sweep": "sweep", "sweep": "sweep",
    "displacement": "displacement", "choch": "choch", "change_of_character": "choch",
    "bos": "bos", "break_of_structure": "bos", "fvg": "fvg", "fair_value_gap": "fvg",
    "retest": "retest", "retest_hold": "retest",
    "invalidation": "invalidation", "structural_invalidation": "invalidation",
}
LESSONS = {
    "structure": "Structure describes the recorded swing or structural state, not a guaranteed move.",
    "sweep": "A sweep alone does not establish reversal; additional confirmation is needed.",
    "displacement": "Recorded displacement provides directional expansion evidence; it is not a standalone entry.",
    "choch": "A CHoCH can be a countertrend retracement, not necessarily a session bias flip.",
    "bos": "A recorded BOS is structural evidence; it does not by itself establish an entry.",
    "fvg": "A recorded gap is a location to evaluate, not proof of a future reaction.",
    "retest": "A retest and a confirmed hold are distinct; consult the recorded checklist.",
    "confirmation": "Outstanding checklist items are not completed confirmations.",
    "htf": "Higher-timeframe context and lower-timeframe momentum are distinct.",
    "snr": "SNR measures directional momentum; it cannot independently trigger entry or exit.",
    "invalidation": "A recorded invalidation defeats that scenario, not necessarily every alternative.",
}
def kind(value):
    return ALIASES.get(value.lower().replace("-", "_").replace(" ", "_")) if isinstance(value,str) else None

def explain_snapshot(snapshot, *, phase):
    if phase not in ("decision_time","hindsight","reconstructed"):
        raise ValueError("invalid education phase")
    if snapshot is None:
        return [dict(concept=k,phase=phase,status="insufficient_evidence", evidence_ids=[],
                     facts=[], explanation="No associated analysis is available.", uncertainty="Unknown.")
                for k in CONCEPTS]
    s=snapshot
    sid=s["snapshot_id"]
    origin=s["provenance"]["analysis_origin"]
    if origin=="engine_reconstructed":
        phase="reconstructed"
    bound=stamp(s["as_of_utc"])
    evidence={k:[] for k in CONCEPTS}
    def add(k, ref, fact):
        evidence[k].append((sid+"/"+ref, fact))
    def event(e, tf=None):
        if not e or not e["completed"] or stamp(e["available_at_utc"])>bound or stamp(e["observed_at_utc"])>bound:
            return
        k=kind(e["kind"])
        if tf:
            add("structure", "event/"+e["id"],dict(timeframe=tf,recorded_kind=e["kind"],
                description=e["description"],available_at=e["available_at_utc"]))
        if k and (k!="structure" or not tf):
            add(k,"event/"+e["id"],dict(timeframe=tf,recorded_kind=e["kind"],
                description=e["description"],available_at=e["available_at_utc"]))
    for tf, values in s["timeframes"].items():
        event(values["structure"], tf)
        snr=values["snr"]
        if snr["completed"] is True and snr["availability"]=="available" and snr["available_at_utc"] and stamp(snr["available_at_utc"])<=bound:
            add("snr","snr/"+tf,dict(timeframe=tf,value=snr["value"],direction=snr["direction"],
                                     slope=snr["slope"],available_at=snr["available_at_utc"]))
    for e in s["observations"]:
        event(e)
    if s["htf_context"] is not None or s["ltf_momentum"] is not None:
        add("htf","context",dict(htf=s["htf_context"],ltf=s["ltf_momentum"],alignment=s["alignment"]))
    for level in s["fair_value_gaps"] or []:
        if stamp(level["available_at_utc"])<=bound:
            add("fvg","level/"+level["id"],dict(timeframe=level["timeframe"],zone=level["zone"],
                recorded_status=level["status"],label=level["label"],available_at=level["available_at_utc"]))
    for sc in (s["preferred_scenario"],s["alternative_scenario"]):
        if sc is None:
            continue
        for c in sc["confirmations"]:
            fact=dict(scenario_id=sc["id"],direction=sc["direction"],confirmation_id=c["id"],
                      recorded_status=c["status"],description=c["description"],source_evidence_id=c["evidence_id"])
            add("confirmation","scenario/"+sc["id"]+"/"+c["id"],fact)
            k=kind(c["id"])
            if k in ("sweep","displacement","choch","bos","retest","fvg"):
                # Even completed checklist is a published assertion, not our own detection.
                add(k,"scenario/"+sc["id"]+"/"+c["id"],fact)
        if sc["invalidation_conditions"] or sc["state"]=="INVALIDATED":
            add("invalidation","scenario/"+sc["id"],dict(scenario_id=sc["id"],
                recorded_state=sc["state"],conditions=sc["invalidation_conditions"]))
    result=[]
    for k, vals in evidence.items():
        facts=[x[1] for x in vals]
        result.append(dict(concept=k,phase=phase,snapshot_id=sid,as_of_utc=s["as_of_utc"],
            analysis_origin=origin,status="recorded_context" if vals else "insufficient_evidence",
            evidence_ids=list(dict.fromkeys(x[0] for x in vals)),facts=facts,
            explanation=(_fact_text(facts)+" "+LESSONS[k]).strip() if vals else "Insufficient recorded evidence for this concept.",
            uncertainty="Published context, not independently detected or proof of user awareness."
                        if vals else "Missing evidence is not evidence of absence."))
    return result

def confirmation_progress(snapshots):
    """Compare successive publications of a given scenario, never other IDs."""
    prev={}
    result=[]
    for s in snapshots:
        for sc in (s["preferred_scenario"],s["alternative_scenario"]):
            if sc is None:
                continue
            for c in sc["confirmations"]:
                key=(s["session_id"],sc["id"],c["id"])
                last=prev.get(key)
                if last and last["status"]!=c["status"]:
                    result.append(dict(phase="hindsight",scenario_id=sc["id"],
                        confirmation_id=c["id"],before=last,after=dict(snapshot_id=s["snapshot_id"],
                        status=c["status"],as_of=s["as_of_utc"],revision=s["revision"]),
                        uncertainty="Publication change; may be a revision, not an intrabar event."))
                prev[key]=dict(snapshot_id=s["snapshot_id"],status=c["status"],
                               as_of=s["as_of_utc"],revision=s["revision"])
    return result

def _fact_text(facts):
    # Render only deterministic facts; the provider never invents numeric values.
    parts=[]
    for f in facts:
        if "confirmation_id" in f:
            parts.append("Scenario "+f["scenario_id"]+" recorded "+f["confirmation_id"]+
                         " as "+f["recorded_status"]+".")
        elif "htf" in f:
            parts.append("Published HTF: "+str(f["htf"])+"; LTF: "+str(f["ltf"])+
                         "; alignment: "+str(f["alignment"])+".")
        elif "value" in f:
            parts.append(f["timeframe"]+" completed SNR: "+str(f["value"])+
                         " ("+str(f["direction"])+"), slope "+str(f["slope"])+".")
        elif "recorded_state" in f:
            parts.append("Scenario "+f["scenario_id"]+" state: "+f["recorded_state"]+
                         "; documented conditions: "+"; ".join(f["conditions"])+".")
        elif "zone" in f:
            parts.append(f["timeframe"]+" gap "+str(f["zone"]["lower"])+"–"+
                         str(f["zone"]["upper"])+"; recorded status "+f["recorded_status"]+".")
        elif "recorded_kind" in f:
            parts.append("Recorded "+f["recorded_kind"]+" ("+str(f["timeframe"] or "timeframe unspecified")+"): "+
                         f["description"]+".")
    return " ".join(parts)

def educational_package(review):
    """Trusted deterministic catalog. No raw journal notes or account metadata."""
    entries=[]
    def emit(text, refs, phase, uncertainty, question):
        if not refs:
            return
        entries.append(dict(id="item:"+str(len(entries)+1),text=text,evidence_ids=list(dict.fromkeys(refs)),
            phase=phase,uncertainty=uncertainty,reflection=question))
    trades=review.get("trades",[review] if "trade_id" in review else [])
    if "attempt_id" in review:
        trades=[review["practice"]] if review.get("practice") else []
        for d in review.get("decisions",[]):
            for e in d.get("education",[]):
                if e["status"]=="recorded_context":
                    emit(e["explanation"],e["evidence_ids"],e["phase"],e["uncertainty"],
                         "What was available at this practice decision, and what had you actually revealed?")
        for group in review.get("hindsight",{}).get("snapshots",[]):
            for e in group:
                if e["status"]=="recorded_context":
                    emit(e["explanation"],e["evidence_ids"],e["phase"],e["uncertainty"],
                         "What did later evidence show that was not known earlier?")
    for t in trades:
        for d in t["decision_time"]["decisions"]:
            for e in d.get("education",[]):
                if e["status"]=="recorded_context":
                    emit(e["explanation"],e["evidence_ids"],e["phase"],
                         e["uncertainty"],"How did this recorded context affect your decision?")
        for a in t["execution_review"]["assessments"]:
            emit(a["rule"]+": "+a["status"]+". "+a["explanation"],
                 [x["id"] for x in a["evidence"]],"execution_review",
                 " ".join(a["limitations"]),"What would you repeat or change about this decision?")
        for n in t["user_observations"]:
            if n["tags"]:
                emit("Your journal explicitly records: "+", ".join(n["tags"])+".",
                     [n["record_id"]],"reflection","Self-reported; no independent psychological conclusion.",
                     "What practical change would address this observation?")
    for m in review.get("market_context",{}).get("sessions",[]):
        for group in m.get("education",[]):
            for e in group:
                if e["status"]=="recorded_context":
                    emit(e["explanation"],e["evidence_ids"],e["phase"],
                         e["uncertainty"],"What changed over the session?")
    for g in review.get("goals",[]):
        emit("Personal goal progress: "+str(g["sample_size"])+" eligible trades; evidence "+str(g["evidence"])+".",
             [g["goal"]["goal_id"]],"reflection","Descriptive only; evidence coverage varies.",
             "Which documented goal should you focus on next?")
    return dict(schema_version="1.0.0",category=review["category"],items=entries,
                limitations=["No evidence of an event is not proof of absence.",
                             "No profitability or psychological conclusions."])

def explain_with_ai(package, adapter=None, *, approved=False):
    """Provider proposes a structured selection and order of grounded explanations.

    Every accepted sentence, evidence ID and uncertainty must match the trusted
    catalog exactly. Personalized focus and reflection can be selected, but
    free prose cannot be reliably fact-checked and is deliberately rejected.
    """
    base=dict(status="deterministic",items=deepcopy(package["items"]),limitations=package["limitations"])
    if adapter is None or approved is not True:
        return base
    try:
        raw=adapter(deepcopy(package))
        if type(raw) is not dict:
            raise ValueError("invalid structured response")
        # Optional composition: provider chooses evidence and pedagogical framing;
        # the local renderer supplies all factual text.
        if set(raw)=={"sections"}:
            frames={"review":"Review the recorded evidence.",
                    "reflect":"Consider this evidence in your reflection.",
                    "practice":"Use these points for a future practice review."}
            sections=raw["sections"]
            if type(sections) is not list or not sections:
                raise ValueError("invalid sections")
            by_id={x["id"]:x for x in package["items"]}
            used=set(); rendered=[]; all_items=[]
            for section in sections:
                if type(section) is not dict or set(section)!={"frame","items"} or section["frame"] not in frames:
                    raise ValueError("unsupported framing")
                items=section["items"]
                if type(items) is not list or not items:
                    raise ValueError("empty section")
                selected=[]
                for selection in items:
                    if type(selection) is not dict or set(selection)!={"id","evidence_ids","phase","uncertainty"}:
                        raise ValueError("unsupported claim")
                    key=selection["id"]
                    if type(key) is not str or key not in by_id or key in used:
                        raise ValueError("unknown or duplicate evidence")
                    item=by_id[key]
                    if any(selection[k]!=item[k] for k in ("evidence_ids","phase","uncertainty")):
                        raise ValueError("unsupported reference, phase or uncertainty")
                    selected.append(deepcopy(item)); used.add(key)
                rendered.append(dict(frame=section["frame"],introduction=frames[section["frame"]],
                                     items=selected))
                all_items.extend(selected)
            return dict(base,status="validated_explanation",items=all_items,sections=rendered)
        if set(raw)!={"items"} or type(raw["items"]) is not list:
            raise ValueError("invalid structured response")
        by_id={x["id"]:x for x in package["items"]}
        chosen=[]
        used=set()
        for x in raw["items"]:
            if type(x) is not dict or set(x)!={"id","text","evidence_ids","phase","uncertainty","reflection"}:
                raise ValueError("invalid explanation")
            key=x["id"]
            if type(key) is not str or key in used or key not in by_id or x!=by_id[key]:
                raise ValueError("unsupported claim, reference, phase or uncertainty")
            chosen.append(deepcopy(by_id[key])); used.add(key)
        if not chosen and by_id:
            raise ValueError("empty explanation")
        return dict(base,status="validated_explanation",items=chosen)
    except Exception:
        return dict(base,status="adapter_failed")
