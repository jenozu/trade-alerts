"""Synthetic evidence, never real user history."""
import pytest
from src.trading_coach import TradingCoach, presentation
from src.session_storage import SessionStorage, stamp
from src.trading_journal import TradingJournal
from tests.test_trading_journal import create, add
from tests.test_session_storage import ready, later, T

CUTOFF="2099-01-01T00:00:00Z"

@pytest.fixture
def setup(tmp_path, monkeypatch):
    clock=[stamp(later(-2))]
    monkeypatch.setattr("src.trading_journal.now",lambda:clock[0])
    monkeypatch.setattr("src.trading_coach.now",lambda:clock[0])
    with SessionStorage(tmp_path) as storage:
        j=TradingJournal(storage)
        yield j,TradingCoach(j),clock

def make(j,clock,q=1,exit=19995,category="actual",fees=0):
    t=create(j,category=category,planned_at=later(-2),planned_entry=20000,
             planned_stop=19990,planned_quantity=1,setup="continuation")
    clock[0]=stamp(later(1))
    f=add(j,t,"buy",q,20000,1,commission=0,fees=fees)
    clock[0]=stamp(later(60))
    add(j,t,"sell",q,exit,60,commission=0,fees=0)
    return t,f

@pytest.mark.parametrize("q,exit,status",[(1,19995,"CONSISTENT WITH PLAN"),
                                          (2,20010,"CONFIRMED DEVIATION")])
def test_outcome_not_discipline(setup,q,exit,status):
    j,c,clock=setup
    t,_=make(j,clock,q,exit)
    r=c.trade_review(t,category="actual",cutoff_utc=later(60))
    a=r["execution_review"]["assessments"]
    assert a[0]["status"]==status
    assert r["outcome"]["label"]=="hindsight"
    assert r["decision_time"]["decisions"][0]["snapshot"] is None
    assert not r["user_observations"]
    assert a[2]["status"]=="INSUFFICIENT EVIDENCE"

def test_future_notes_and_revision(setup):
    j,c,clock=setup
    t,_=make(j,clock,fees=None)
    before=c.save_review(category="actual",scope="trade",subject=t,cutoff_utc=later(60))
    assert before["body"]["outcome"]["metrics"]["net_realized_usd"] is None
    clock[0]=stamp(later(61))
    j.add_note(t,text="synthetic distraction",observations=["distraction_during_execution"])
    assert c.trade_review(t,category="actual",cutoff_utc=later(60))==before["body"]
    after=c.save_review(category="actual",scope="trade",subject=t,cutoff_utc=later(61),
                        parent_id=before["review_id"])
    assert len(after["body"]["user_observations"])==1
    assert c.get_review(before["review_id"],category="actual")==before
    assert len(c.history(category="actual",scope="trade",subject=t))==2
    with pytest.raises(ValueError):
        c.get_review(before["review_id"],category="replay")

def test_snapshot_and_isolation(setup):
    j,c,clock=setup
    s=ready()
    j.storage.append_snapshot(s)
    t,f=make(j,clock,category="replay")
    j.associate(t,decision_id=f,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
    r=c.practice_review(t,cutoff_utc=later(60))["practice"]
    assert any(d["snapshot"] and d["snapshot"]["snapshot_id"]==s["snapshot_id"]
               for d in r["decision_time"]["decisions"])
    assert all(d["user_viewed"] is None for d in r["decision_time"]["decisions"])
    assert r["execution_review"]["assessments"][2]["status"]=="POSSIBLE DEVIATION"
    with pytest.raises(ValueError):
        c.trade_review(t,category="actual",cutoff_utc=CUTOFF)

@pytest.mark.parametrize("period,key",[("day","2026-12-10"),("week","2026-12-07"),("month","2026-12")])
def test_period_and_goal(setup,period,key):
    j,c,clock=setup
    c.define_goal(category="actual",text="Synthetic size goal",rule_id="position_size")
    t,_=make(j,clock)
    r=c.period_review(category="actual",cutoff_utc=later(60),period=period,key=key)
    assert r["coverage"]["entry_cohort"]==1
    assert r["analytics"]["summary"]["trade_count"]==1
    assert r["goals"][0]["sample_size"]==1
    assert r["trends"]["note_coverage"]==0
    assert r["trades"][0]["trade_id"]==t

def test_adapter_fails_closed(setup):
    j,c,clock=setup
    t,_=make(j,clock,2)
    r=c.trade_review(t,category="actual",cutoff_utc=later(60))
    def fail(_):
        raise RuntimeError("synthetic")
    assert presentation(r,fail)["status"]=="deterministic"
    assert presentation(r,fail,approved=True)["status"]=="adapter_failed"
    assert presentation(r,lambda _:{"lesson_ids":["future"]},approved=True)["status"]=="adapter_failed"
    assert presentation(r,lambda _:{"lesson_ids":[],"claim":"invented"},approved=True)["status"]=="adapter_failed"
    assert presentation(r,lambda _:{"lesson_ids":[r["lessons"][0]["id"]]},approved=True)["status"]=="validated_selection"

def test_missing_execution(setup):
    j,c,clock=setup
    t=create(j)
    r=c.trade_review(t,category="actual",cutoff_utc=later(1))
    assert r["execution_review"]["assessments"][0]["status"]=="NOT APPLICABLE"
    assert r["decision_time"]["contemporaneous_plan"] is None

def test_plan_created_after_decision(setup):
    j,c,clock=setup
    s=ready()
    j.storage.append_snapshot(s)
    clock[0]=stamp(later(1))
    t=create(j,category="replay",planned_at=later(1),planned_entry=20000,
             planned_stop=19990,planned_quantity=1,setup="continuation")
    clock[0]=stamp(later(2))
    f=add(j,t,"buy",1,20000,2)
    j.associate(t,decision_id=f,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
    r=c.practice_review(t,cutoff_utc=later(2))["practice"]
    assert r["decision_time"]["contemporaneous_plan"] is None
    assert r["execution_review"]["plan_recorded_before_entry"] is True

def test_reject_future_snapshot_even_if_adapter_tampered(setup,monkeypatch):
    j,c,clock=setup
    s=ready()
    j.storage.append_snapshot(s)
    t,f=make(j,clock,category="replay")
    j.associate(t,decision_id=f,decision_at=T,session_id=s["session_id"],snapshot_id=s["snapshot_id"])
    original=j.decision_snapshot
    def future(tid,did,**kwargs):
        v=original(tid,did,**kwargs)
        return dict(v,analysis_at_utc=later(2)) if v else None
    monkeypatch.setattr(j,"decision_snapshot",future)
    with pytest.raises(ValueError,match="future decision evidence"):
        c.practice_review(t,cutoff_utc=later(60))

def test_contextual_education_missing_and_recorded(setup):
    from src.coach_education import explain_snapshot
    j,c,clock=setup
    s=ready()
    items={e["concept"]:e for e in explain_snapshot(s,phase="decision_time")}
    assert items["htf"]["facts"][0]["htf"]==s["htf_context"]
    assert items["snr"]["facts"][0]["value"]==0
    assert items["sweep"]["status"]=="insufficient_evidence"
    assert items["retest"]["facts"][0]["recorded_status"]=="outstanding"
    assert any(f.get("recorded_status")=="completed" for f in items["displacement"]["facts"])
    assert any(f.get("recorded_kind")=="displacement" for f in items["displacement"]["facts"])
    assert "completed" in items["displacement"]["explanation"]
    assert all(e["status"]=="insufficient_evidence" for e in explain_snapshot(None,phase="decision_time"))
    s["timeframes"]["1m"]["snr"]["completed"]=False
    assert next(e for e in explain_snapshot(s,phase="decision_time") if e["concept"]=="snr")["status"]=="insufficient_evidence"

def test_contextual_future_observation_and_reconstruction():
    from src.coach_education import explain_snapshot
    s=ready()
    s["observations"]=[dict(id="future",kind="liquidity_sweep",description="future",
                            completed=True,observed_at_utc=later(2),available_at_utc=later(2))]
    x=explain_snapshot(s,phase="decision_time")
    assert next(e for e in x if e["concept"]=="sweep")["status"]=="insufficient_evidence"
    s["provenance"]["analysis_origin"]="engine_reconstructed"
    assert all(e["phase"]=="reconstructed" for e in explain_snapshot(s,phase="decision_time"))

def test_confirmation_publication_progression():
    from src.coach_education import confirmation_progress
    from copy import deepcopy
    s=ready()
    n=deepcopy(s)
    n["snapshot_id"]="later"
    n["revision"]=1
    n["preferred_scenario"]["confirmations"][1]["status"]="completed"
    p=confirmation_progress([s,n])
    assert p[0]["before"]["status"]=="outstanding" and p[0]["phase"]=="hindsight"
    assert p[0]["after"]["snapshot_id"]=="later"

@pytest.mark.parametrize("field,value",[
    ("text","guaranteed profit"),("evidence_ids",["unknown"]),
    ("phase","decision_time"),("uncertainty","certain"),("reflection","new trade signal")])
def test_structured_ai_rejects_claims(setup,field,value):
    j,c,clock=setup
    t,_=make(j,clock,2)
    r=c.trade_review(t,category="actual",cutoff_utc=later(60))
    def unsupported(p):
        item=p["items"][0]
        item[field]=value
        return {"items":[item]}
    result=c.explain(r,unsupported,approved=True)
    assert result["status"]=="adapter_failed"
    assert result["items"]==c.educational_package(r)["items"]

def test_structured_ai_personalization_and_privacy(setup):
    j,c,clock=setup
    t,_=make(j,clock)
    j.add_note(t,text="private note not transmitted",observations=["distraction_during_execution"])
    r=c.trade_review(t,category="actual",cutoff_utc=later(60))
    def provider(p):
        assert "private note not transmitted" not in str(p)
        item=next(i for i in p["items"] if "distraction_during_execution" in i["text"])
        return {"items":[item]}
    assert c.explain(r,provider)["status"]=="deterministic"
    answer=c.explain(r,provider,approved=True)
    assert answer["status"]=="validated_explanation"
    assert "Self-reported" in answer["items"][0]["uncertainty"]
    def fail(_):
        raise TimeoutError()
    assert c.explain(r,fail,approved=True)["status"]=="adapter_failed"

def test_ai_composes_only_grounded_sections(setup):
    j,c,clock=setup
    t,_=make(j,clock)
    r=c.trade_review(t,category="actual",cutoff_utc=later(60))
    def provider(p):
        x=p["items"][0]
        return {"sections":[{"frame":"reflect","items":[{k:x[k] for k in ("id","evidence_ids","phase","uncertainty")}]}]}
    answer=c.explain(r,provider,approved=True)
    assert answer["status"]=="validated_explanation"
    assert answer["sections"][0]["items"]==answer["items"]
    def invented(p):
        result=provider(p)
        result["sections"][0]["items"][0]["claim"]="new unsupported signal"
        return result
    assert c.explain(r,invented,approved=True)["status"]=="adapter_failed"
