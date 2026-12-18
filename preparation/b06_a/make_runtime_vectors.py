"""Generate portable positive/negative B02->B06 schema-v2 golden cases.

No provider, listener or installed extension. The P-256 private scalar 1
and fixture authentication bytes are intentionally public TEST-ONLY values.
"""
import base64
import hashlib
import json
from copy import deepcopy
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from dashboard.context_fixtures import build_context_fixture
from preparation.b06_a.runtime_adapter import ms, identity_for, project_frozen
from preparation.b06_a.producer import SyntheticProducer, encoded, mac

AUD = "chrome-extension://"+"a"*32
SECRET = bytes([1])*32


def build():
    bundle, _, _ = build_context_fixture("developing")
    snap=bundle["snapshot"]
    t=ms(snap["as_of_utc"])
    original=dict(issuedAt=t, serverLeaseExpiresAt=t+20000, monotonicDeadline=21000)
    from datetime import datetime, timedelta
    value=dict(mode="synthetic",status="context_ready_analysis_pending",
        bundle=dict(snapshot=snap),
        display=dict(analysis_stage="context_first",contextual_levels=bundle["contextual_levels"]),
        publication_issued_utc=snap["as_of_utc"],
        publication_expires_utc=(datetime.fromisoformat(snap["as_of_utc"])+timedelta(seconds=20)).isoformat())
    project=project_frozen(value,original=original,now_ms=t+100)
    clock=dict(w=t+100,m=1100)
    p=SyntheticProducer(identity=identity_for(snap),audience=AUD,port=18765,
        wall=lambda:clock["w"],mono=lambda:clock["m"],fixture_secret=SECRET)
    p._key=ec.derive_private_key(1,ec.SECP256R1())
    der=p._key.public_key().public_bytes(serialization.Encoding.DER,
                                         serialization.PublicFormat.SubjectPublicKeyInfo)
    p.public_key,p.key_id=base64.b64encode(der).decode("ascii"),hashlib.sha256(der).hexdigest()
    p.instance_id="instance:runtime:vector:1"
    p._challenge="server-nonce-runtime-000001"
    offer=p.pairing_offer()
    client_nonce="client-nonce-runtime-vectors-00001"
    transcript=dict(offer,client_nonce=client_nonce)
    p.pair_fixture(client_nonce=client_nonce,proof=mac(SECRET,transcript),
                   independently_pinned_key_id=p.key_id)
    auth=bytes.fromhex(mac(SECRET,dict(transcript,purpose="b06-fixture-request-key-v1")))
    p.commit_fixture(project,original=original)
    out=[]
    def request(name,operation="projection",target=None):
        nonce=("request-runtime-"+name).ljust(32,"0")
        body=dict(purpose="b06-fixture-request-v1",instance_id=p.instance_id,
                  audience=AUD,nonce=nonce,identity=identity_for(snap),operation=operation,target=target)
        raw=encoded(dict(body,auth=mac(auth,body)))
        env=p.handle_fixture(peer="127.0.0.1",host="127.0.0.1:18765",origin=AUD,
            method="POST",path="/b06/v1/projection",content_type="application/json",body=raw)
        out.append(dict(name=name,now=clock["w"],request_wire=raw.decode("ascii"),response=env))
        return env
    current=request("current")
    target=dict(event=current["publication_event_seq"],snapshot_id=current["meta"]["snapshot_id"],
                digest=current["meta"]["digest"])
    clock["w"]+=10;clock["m"]+=10
    request("recheck","currentness",target)
    request("superseded","currentness",dict(target,digest="0"*64))
    p.invalidate("invalidated")
    request("invalidated","currentness",target)
    negative={}
    for name,alter,at in [
        ("historical",lambda v:v.update(status="historical"),t+100),
        ("stale",lambda v:v["display"]["contextual_levels"].update(fresh=False),t+100),
        ("expired",lambda v:None,t+20000),
        ("wrong_stage",lambda v:v["display"].update(analysis_stage="historical"),t+100),
    ]:
        v=deepcopy(value);alter(v)
        try:
            project_frozen(v,original=original,now_ms=at)
            raise AssertionError("negative case unexpectedly eligible: "+name)
        except ValueError as exc:
            negative[name]=str(exc)
    return dict(schema_version=2,purpose="current_contextual_projection",
                note="PUBLIC TEST-ONLY scalar 1, synthetic MNQZ26, no transport or market data",
                origin=dict(runtime="663ac523c49615f391dcf15cf71307d51e0a98a2",
                            standalone_producer="e8d8a266d093abe76b4a20da5f263b404dd74edb"),
                identity=identity_for(snap),public_key=p.public_key,
                key_id=p.key_id,positive_and_signed_negative=out,
                negative_projection=negative)


if __name__=="__main__":
    result=build()
    compact=json.dumps(result,separators=(",",":"),sort_keys=True)
    print("B02_B06_RUNTIME_VECTOR_BEGIN")
    print(compact)
    print("B02_B06_RUNTIME_VECTOR_END")
