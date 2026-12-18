"""B02/ B06-A synthetic canonical publication -> exact v2 contract seam."""
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
import base64
import json
import subprocess
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from dashboard.context_fixtures import build_context_fixture
from preparation.b06_a.runtime_adapter import identity_for, ms, project_frozen, ContextualProjectionBridge
from preparation.b06_a.producer import SyntheticProducer, encoded, mac, token

AUD = "chrome-extension://" + "a"*32
SECRET = b"\x01"*32


def canonical_context(case="developing"):
    bundle, _, _ = build_context_fixture(case)
    snap = bundle["snapshot"]
    at = ms(snap["as_of_utc"])
    original = dict(issuedAt=at, serverLeaseExpiresAt=at+20000, monotonicDeadline=21000)
    value = dict(mode="synthetic", status="context_ready_analysis_pending",
                 bundle=dict(snapshot=snap), display=dict(
                     analysis_stage="context_first", contextual_levels=bundle["contextual_levels"]),
                 publication_issued_utc=snap["as_of_utc"],
                 publication_expires_utc=(__import__("datetime").datetime.fromisoformat(snap["as_of_utc"])+timedelta(seconds=20)).isoformat())
    return value, original, at


def paired_producer(identity, at):
    clock = {"w":at+100,"m":1100}
    p = SyntheticProducer(identity=identity, audience=AUD, port=18765,
                          wall=lambda:clock["w"],mono=lambda:clock["m"],
                          fixture_secret=b"\x01"*32)
    offer = p.pairing_offer()
    client_nonce = "client-nonce-runtime-0000000000001"
    transcript = dict(offer, client_nonce=client_nonce)
    p.pair_fixture(client_nonce=client_nonce,proof=mac(b"\x01"*32,transcript),
                   independently_pinned_key_id=p.key_id)
    auth = bytes.fromhex(mac(b"\x01"*32,dict(transcript,purpose="b06-fixture-request-key-v1")))
    def exchange(name, operation="projection", target=None):
        nonce = ("request-runtime-"+name).ljust(32,"0")
        body = dict(purpose="b06-fixture-request-v1",instance_id=p.instance_id,
                    audience=AUD,nonce=nonce,identity=identity,
                    operation=operation,target=target)
        wire=encoded(dict(body,auth=mac(auth,body)))
        env=p.handle_fixture(peer="127.0.0.1",host="127.0.0.1:18765",origin=AUD,
                             method="POST",path="/b06/v1/projection",
                             content_type="application/json",body=wire)
        return env,wire
    return p,clock,exchange


class Integration(unittest.TestCase):
    def test_validated_context_projection_and_python_node_signature(self):
        value,orig,at=canonical_context()
        projection=project_frozen(value,original=orig,now_ms=at+100)
        self.assertEqual(projection["meta"]["contract_id"],"SYNTH:MNQ:2026-12")
        self.assertEqual(projection["meta"]["contract"],"MNQZ26")
        self.assertEqual(projection["meta"]["revision"],0)
        self.assertEqual(projection["status"],"context_ready_analysis_pending")
        self.assertEqual(len(projection["lines"]),8)
        self.assertEqual(projection["unavailable"],["support","resistance","liquidity"])
        self.assertTrue(all(x["id"].startswith("drawing:") for x in projection["lines"]))
        self.assertNotIn("preferred_scenario",projection)
        self.assertNotIn("entry",projection)
        p,clock,exchange=paired_producer(identity_for(value["bundle"]["snapshot"]),at)
        p.commit_fixture(projection,original=orig)
        current,_=exchange("current")
        self.assertTrue(current["context_current"])
        self.assertEqual(current["schema_version"],2)
        self.assertEqual(current["meta"]["originalExpiresAt"],at+20000)
        self.assertEqual(current["payload"]["expiresAt"],at+20000)
        self.assertEqual(current["readiness"],"context_ready_analysis_pending")
        self.assertEqual(current["meta"]["contract_id"],"SYNTH:MNQ:2026-12")
        subprocess.run(["node",str(Path(__file__).with_name("verify.mjs")),"--stdin"],
                       input=json.dumps({"envelope":current,"public_key":p.public_key}),
                       text=True,check=True)

    def test_negative_stale_historical_wrong_stage_and_missing_causal_evidence(self):
        value,orig,at=canonical_context()
        bad=deepcopy(value);bad["status"]="historical"
        with self.assertRaisesRegex(ValueError,"NOT_CURRENT_CONTEXT"):
            project_frozen(bad,original=orig,now_ms=at+100)
        bad=deepcopy(value);bad["display"]["analysis_stage"]="historical"
        with self.assertRaisesRegex(ValueError,"CONTEXT_REVISION"):
            project_frozen(bad,original=orig,now_ms=at+100)
        bad=deepcopy(value);bad["display"]["contextual_levels"]["fresh"]=False
        with self.assertRaisesRegex(ValueError,"STALE_CONTEXT"):
            project_frozen(bad,original=orig,now_ms=at+100)
        bad=deepcopy(value);bad["display"]["contextual_levels"]["market_feed"]["last_received_utc"]=None
        with self.assertRaisesRegex(ValueError,"MISSING_CAUSAL_EVIDENCE"):
            project_frozen(bad,original=orig,now_ms=at+100)
        bad=deepcopy(value);bad["display"]["contextual_levels"]["session_id"]="forged"
        with self.assertRaisesRegex(ValueError,"CONTEXT_MISMATCH"):
            project_frozen(bad,original=orig,now_ms=at+100)
        bad=deepcopy(value);bad["mode"]="live"
        with self.assertRaisesRegex(ValueError,"NOT_CURRENT_CONTEXT"):
            project_frozen(bad,original=orig,now_ms=at+100)

    def test_expiry_equality_no_renewal_and_signed_invalidation(self):
        value,orig,at=canonical_context()
        with self.assertRaisesRegex(ValueError,"EXPIRED"):
            project_frozen(value,original=orig,now_ms=at+20000)
        p,clock,exchange=paired_producer(identity_for(value["bundle"]["snapshot"]),at)
        p.commit_fixture(project_frozen(value,original=orig,now_ms=at+100),original=orig)
        a,_=exchange("first")
        clock["w"]+=100;clock["m"]+=100
        b,_=exchange("second")
        self.assertEqual(a["publication_event_seq"],b["publication_event_seq"])
        self.assertEqual(a["meta"],b["meta"])
        self.assertEqual(a["payload"],b["payload"])
        self.assertNotEqual(a["request_nonce"],b["request_nonce"])
        p.invalidate("invalidated")
        c,_=exchange("invalidated","currentness",dict(
            event=a["publication_event_seq"],
            snapshot_id=a["meta"]["snapshot_id"],digest=a["meta"]["digest"]))
        self.assertFalse(c["context_current"])
        self.assertNotIn("payload",c)
        self.assertGreater(c["publication_event_seq"],a["publication_event_seq"])
        subprocess.run(["node",str(Path(__file__).with_name("verify.mjs")),"--stdin"],
                       input=json.dumps({"envelope":c,"public_key":p.public_key}),
                       text=True,check=True)

    def test_noncurrent_and_partial_cannot_authorize_structural_lines(self):
        value,orig,at=canonical_context()
        projection=project_frozen(value,original=orig,now_ms=at+100)
        self.assertEqual(projection["unsupported_zones"],[])
        self.assertTrue({"support","resistance","liquidity"} <= set(projection["unavailable"]))
        bad=deepcopy(value)
        bad["display"]["contextual_levels"]["entries"].append({
            "category":"levels","level":deepcopy(bad["display"]["contextual_levels"]["entries"][0]["level"]),
            "drawing":deepcopy(bad["display"]["contextual_levels"]["entries"][0]["drawing"])})
        with self.assertRaisesRegex(ValueError,"INCOMPLETE_PAIR|UNVALIDATED_EXTRA_LEVEL"):
            project_frozen(bad,original=orig,now_ms=at+100)

    def test_original_lease_not_reissued(self):
        value,orig,at=canonical_context()
        bad=dict(orig,serverLeaseExpiresAt=orig["serverLeaseExpiresAt"]+1000)
        with self.assertRaisesRegex(ValueError,"ORIGINAL_LEASE"):
            project_frozen(value,original=bad,now_ms=at+100)
        bad=deepcopy(value)
        bad["publication_issued_utc"]=(__import__("datetime").datetime.fromisoformat(
            value["publication_issued_utc"])+timedelta(seconds=1)).isoformat()
        with self.assertRaisesRegex(ValueError,"ORIGINAL_LEASE"):
            project_frozen(bad,original=orig,now_ms=at+100)


    def test_runtime_invalidation_callback_is_synchronous_and_never_renews(self):
        from datetime import datetime
        from threading import RLock
        value, original, at = canonical_context()
        identity = identity_for(value["bundle"]["snapshot"])
        producer, clock, exchange = paired_producer(identity, at)
        class PublicationStub:
            def __init__(self):
                self.value = deepcopy(value)
                self.issued_utc = datetime.fromisoformat(value["publication_issued_utc"])
                self.expires_utc = datetime.fromisoformat(value["publication_expires_utc"])
                self.at = 1.0
                self.lease = 20
            def get(self): return deepcopy(self.value)
            def set(self, v): self.value = deepcopy(v)
        class RuntimeStub:
            mode = "synthetic"
            writer = RLock()
            def __init__(self):
                self.publication = PublicationStub()
                self.on_publish = lambda v: None
        runtime = RuntimeStub()
        bridge = ContextualProjectionBridge(runtime, producer, clock_ms=lambda:clock["w"])
        self.assertTrue(bridge.attach())
        current, _ = exchange("hook-current")
        self.assertTrue(current["context_current"])
        event = current["publication_event_seq"]
        self.assertTrue(bridge.capture())
        repeat, _ = exchange("hook-repeat")
        self.assertEqual(repeat["publication_event_seq"], event)
        self.assertEqual(repeat["meta"], current["meta"])
        with runtime.writer:
            runtime.publication.set(dict(mode="synthetic", status="feed_unhealthy", bundle=None))
            runtime.on_publish(runtime.publication.get())
        blocked, _ = exchange("hook-blocked")
        self.assertFalse(blocked["context_current"])
        self.assertNotIn("payload", blocked)
        self.assertGreater(blocked["publication_event_seq"], event)

    def test_persisted_runtime_vectors_are_reproducible_and_node_verified(self):
        from preparation.b06_a.make_runtime_vectors import build
        stored = json.loads(Path(__file__).with_name("runtime_vectors.json").read_text())
        generated = build()
        def unsigned(v):
            if isinstance(v, dict):
                return {k: unsigned(x) for k, x in v.items() if k != "signature"}
            return [unsigned(x) for x in v] if isinstance(v, list) else v
        self.assertEqual(unsigned(stored), unsigned(generated))
        subprocess.run(["node", str(Path(__file__).with_name("verify_runtime_vectors.mjs"))],
                       check=True)


    def test_actual_b02_runtime_old_synthetic_observation_fails_closed(self):
        """Real accepted Orchestrator path, no simulated freshness promotion."""
        from src.live_first_runtime import Orchestrator, Publication
        from src.live_first_sources import Synthetic
        src = Synthetic()
        src.step(); src.step()
        runtime = Orchestrator("synthetic", approved_gaps=src.gaps,
                               publication=Publication(), background_strategy=True)
        jobs = []
        runtime._submit = jobs.append
        try:
            runtime.consume(src.view())
            current = runtime.publication.get()
            self.assertIsNotNone(current.get("bundle"))
            snap = current["bundle"]["snapshot"]
            self.assertEqual(snap["instrument"]["contract_id"], "SYNTH:MNQ:2026-12")
            p, clock, exchange = paired_producer(identity_for(snap), ms(snap["as_of_utc"]))
            bridge = ContextualProjectionBridge(runtime, p)
            # Actual runtime publication has today's original server lease;
            # original synthetic market receipts are from the recorded fixture
            # and must NOT be converted into current market authority.
            self.assertFalse(bridge.attach())
            rejected, _ = exchange("b02-stale")
            self.assertFalse(rejected["context_current"])
            self.assertNotIn("payload", rejected)
            runtime.block("feed_unhealthy")
            blocked, _ = exchange("b02-block")
            self.assertFalse(blocked["context_current"])
            self.assertNotIn("payload", blocked)
        finally:
            runtime.close_worker()


if __name__ == "__main__":
    unittest.main()
