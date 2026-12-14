"""Optional replay adapter integration. CI overlays exact approved PR32 sources."""
import pytest
from src.trading_coach import TradingCoach
from src.session_storage import SessionStorage
from src.trading_journal import TradingJournal

pytest.importorskip("src.blind_practice")
from src.blind_practice import BlindPractice
from examples.live_first_market_replay import T, at, populate

@pytest.fixture
def practice(tmp_path):
    with SessionStorage(tmp_path) as store:
        sid=populate(store)
        p=BlindPractice(store,sid,start=T,max_fill_per_bar=2)
        p.create_trade(direction="long",entry=20004,stop=19990,size=3,
                       targets=[(20010,1),(20020,2)])
        yield TradingCoach(TradingJournal(store)),p

def test_replay_review_gate_and_sequence(practice):
    c,p=practice
    p.submit(size=1)
    with pytest.raises(ValueError,match="explicit"):
        c.replay_attempt_review(p,reveal_future=True)
    p.reveal_analysis()
    p.step_candle()
    p.note("synthetic")
    p.set_mode("review")
    with pytest.raises(ValueError,match="explicit"):
        c.replay_attempt_review(p)
    r=c.replay_attempt_review(p,reveal_future=True)
    assert r["attempt_id"]==p.attempt_id and r["entry_assistance"]=="independent"
    assert r["reveal_events"][0]["kind"]=="analysis_reveal"
    assert r["decisions"][1]["analysis"]["revision"]==0
    assert r["decisions"][-1]["exposure"]=="assisted"
    assert r["practice"]["category"]=="replay"
    assert all(d["user_viewed"] is None for d in r["decisions"])
    p.set_mode("blind")
    with pytest.raises(ValueError,match="hindsight"):
        p.submit(size=1)

def test_ambiguous_fill_separate_and_progress(practice):
    c,p=practice
    p.submit(size=3)
    for _ in range(4):
        p.step_candle()
    p.set_mode("review")
    q=p.new_attempt(start=T)
    q.create_trade(direction="long",entry=20004,stop=19990,size=1)
    q.set_mode("guided")
    q.submit(size=1)
    q.step_candle()
    q.set_mode("review")
    r=c.replay_progress([p,q],reveal_future=True)
    assert len(r["groups"])==2
    first=r["attempts"][0]
    assert first["ambiguity"] and first["ambiguity"][-1]["assumed"]["policy"]=="stop_first"
    assert len(first["practice"]["execution_review"]["fills"])==3
    assert first["practice"]["execution_review"]["assessments"][0]["status"]=="CONSISTENT WITH PLAN"
    assert r["attempts"][1]["entry_assistance"]=="assisted"
    assert r["attempts"][1]["repeat_recording"]
    assert c.journal.list(category="actual")==[]

def test_replay_stale_handle(practice):
    c,p=practice
    p.set_mode("review")
    stale=BlindPractice(p.storage,attempt_id=p.attempt_id)
    p.review()
    with pytest.raises(ValueError,match="stale"):
        c.replay_attempt_review(stale,reveal_future=True)

def test_saved_attempt_revisions(practice):
    c,p=practice
    p.submit(size=1)
    p.step_candle()
    p.set_mode("review")
    a=c.save_replay_attempt_review(p,reveal_future=True)
    b=c.save_replay_attempt_review(p,reveal_future=True,parent_id=a["review_id"])
    assert b["parent_id"]==a["review_id"]
    assert c.get_review(a["review_id"],category="replay")==a
    assert len(c.history(category="replay",scope="practice",subject=p.attempt_id))==2
    with pytest.raises(ValueError):
        c.get_review(a["review_id"],category="actual")

def test_replay_education_package(practice):
    c,p=practice
    p.submit(size=1)
    p.step_candle()
    p.set_mode("review")
    r=c.replay_attempt_review(p,reveal_future=True)
    package=c.educational_package(r)
    assert package["category"]=="replay"
    assert any(x["phase"]=="decision_time" for x in package["items"])
    assert any(x["phase"]=="hindsight" for x in package["items"])
    assert c.explain(r)["status"]=="deterministic"

def test_unverified_external_fill_rejected(practice):
    c,p=practice
    p.submit(size=1)
    p.step_candle()
    tid=p.view()["practice"]["trade"]["trade_id"]
    # A manual replay journal fill is not an execution produced by the attempt.
    c.journal.add_fill(tid,side="buy",quantity=1,price=20005,executed_at=at(60))
    p.set_mode("review")
    with pytest.raises(ValueError,match="unverified simulator fill"):
        c.replay_attempt_review(p,reveal_future=True)
