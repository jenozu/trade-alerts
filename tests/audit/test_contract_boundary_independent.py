from copy import deepcopy
import json
from pathlib import Path
import pytest
from jsonschema import Draft202012Validator
from src.live_contracts import validate_snapshot, ContractError
from tests.test_live_setup_state import _candidate, _observation
from live_setup_state import arm_scenario, advance_scenario

ROOT = Path(__file__).resolve().parents[2]
def fixture(name="ready"):
    return json.loads((ROOT/"tests"/"fixtures"/"live_first"/(name+".json")).read_text())
def schema():
    return Draft202012Validator(json.loads((ROOT/"schemas"/"live_first"/"v1.schema.json").read_text()))
@pytest.mark.parametrize("name",["ready","no_analysis"])
def test_schema_and_python_fixture_agree(name):
    s=fixture(name)
    schema().validate(s)
    assert validate_snapshot(s)==s

def test_semantic_stop_rule_needs_python_validator():
    s=fixture()
    s["preferred_scenario"]["stop_loss"]=s["preferred_scenario"]["entry_zone"]["upper"]+1
    schema().validate(s)
    with pytest.raises(ContractError):
        validate_snapshot(s)

def test_s003_same_evidence_reused_for_distinct_confirmations():
    s=fixture()
    q=s["preferred_scenario"]
    q["state"]=s["setup_state"]="ENTRY VALID"
    q["confirmations"][1].update(status="completed",evidence_id=q["confirmations"][0]["evidence_id"])
    assert validate_snapshot(s)==s

def test_s001_isolated_helper_repeated_observation_can_advance():
    c=_candidate("long","continuation")
    obs=_observation("long",structure={"bullish_displacement_structure_break_event":True,"bullish_structure_close_break":True,"bullish_bos":True,"bullish_continuation_sequence":True},fvgs={"bullish_fvg_retest_hold":True})
    record,_=arm_scenario(c,obs)
    states=[]
    for _ in range(7):
        record,_=advance_scenario(record,c,obs)
        states.append(record["current_state"])
    assert states[-1]=="ENTRY_VALID"
    assert len(set(states))==7
    # The live adapter's new_bar gate is distinct; this is helper-only evidence.
