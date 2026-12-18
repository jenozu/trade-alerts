"""Run from repository root: python -m unittest discover -s preparation/b06_a -p 'test_*.py'."""
import base64
import json
import subprocess
import unittest
from copy import deepcopy
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from producer import SyntheticProducer, canonical, encoded, mac, parse, token

HERE = Path(__file__).parent
T = 1800000000000
AUD = "chrome-extension://"+"a"*32
SECRET = b"\x01"*32 # synthetic only
IDENTITY = dict(symbol="MNQ",namespace="synthetic",data_source="synthetic",metadata_verified=False,
                contract="MNQH27",contract_id="SYNTH:MNQ:MNQH27",rollover_id="roll:1",
                session_id="session:1",trading_date="2027-01-15")

def fixture():
    meta = dict(IDENTITY,snapshot_id="snapshot:1",asOf=T,analysisAt=T,sequence=1,revision=0,
                supersedes_id=None,providerObservedAt=T,completedAt=T,
                providerExpiresAt=T+15000,completedExpiresAt=T+90000)
    lines = [dict(id="drawing:"+str(i)*24,category="prior-day",label=l,price=p,color="#d4af37",width=2,style=0)
             for i,l,p in [(1,"pdh",20005.25),(2,"pdl",20000)]]
    unavailable = ["london","overnight","premarket","support","resistance","liquidity"]
    readiness = {c:dict(status="unavailable",expected=0,observed=0,missing=0) for c in unavailable[:3]}
    readiness["prior-day"] = dict(status="final",expected=390,observed=390,missing=0)
    return dict(kind="canonical_context",status="context_ready_analysis_pending",meta=meta,lines=lines,
                states={l["id"]:"final" for l in lines},unavailable=unavailable,unsupported_zones=[],readiness=readiness)

class Protocol(unittest.TestCase):
    def setUp(self):
        self.w, self.m = T, 1000
        self.p = SyntheticProducer(identity=IDENTITY,audience=AUD,port=18765,wall=lambda:self.w,
                                   mono=lambda:self.m,fixture_secret=SECRET)
        offer = self.p.pairing_offer()
        transcript = dict(offer,client_nonce=token())
        self.p.pair_fixture(client_nonce=transcript["client_nonce"],proof=mac(SECRET,transcript),
                            independently_pinned_key_id=self.p.key_id)
        self.auth = bytes.fromhex(mac(SECRET,dict(transcript,purpose="b06-fixture-request-key-v1")))
        self.p.commit_fixture(fixture())
    def advance(self, ms):
        self.w += ms
        self.m += ms
    def request(self, op="projection", target=None, nonce=None, **over):
        q = dict(purpose="b06-fixture-request-v1",instance_id=self.p.instance_id,audience=AUD,
                 nonce=nonce or token(),identity=IDENTITY,operation=op,target=target)
        q.update(over)
        return encoded(dict(q,auth=mac(self.auth,q)))
    def handle(self, body=None, **over):
        args = dict(peer="127.0.0.1",host="127.0.0.1:18765",origin=AUD,method="POST",
                    path="/b06/v1/projection",content_type="application/json",body=body or self.request())
        args.update(over)
        return self.p.handle_fixture(**args)
    def test_context_only_and_nonce_bound_currentness(self):
        e = self.handle()
        self.assertTrue(e["context_current"])
        self.assertEqual(len(e["payload"]["lines"]),2)
        self.assertNotIn("actionable",e)
        self.assertEqual(e["meta"]["originalExpiresAt"],T+15000)
        target = dict(event=e["publication_event_seq"],snapshot_id=e["meta"]["snapshot_id"],digest=e["meta"]["digest"])
        self.advance(10)
        permit = self.handle(self.request("currentness",target))
        self.assertTrue(permit["context_current"])
        self.assertEqual(e["meta"],permit["meta"])
        self.assertNotEqual(e["request_nonce"],permit["request_nonce"])
        self.assertEqual(e["publication_event_seq"],permit["publication_event_seq"])
        self.assertLessEqual(permit["response"]["expiresAt"],e["meta"]["originalExpiresAt"])
        self.p.invalidate()
        rejected = self.handle(self.request("currentness",target))
        self.assertFalse(rejected["context_current"])
        self.assertNotIn("payload",rejected)
        self.assertGreater(rejected["publication_event_seq"],e["publication_event_seq"])
    def test_revision_original_clocks_and_supersedes(self):
        first = self.handle()
        self.advance(100)
        p = fixture()
        p["status"]="ready"
        p["meta"].update(snapshot_id="snapshot:2",revision=1,sequence=2,supersedes_id="snapshot:1",analysisAt=self.w)
        self.p.commit_fixture(p)
        second = self.handle()
        for k in ("issuedAt","serverLeaseExpiresAt","providerExpiresAt","completedExpiresAt","originalExpiresAt"):
            self.assertEqual(first["meta"][k],second["meta"][k])
        self.assertGreater(second["publication_event_seq"],first["publication_event_seq"])
        self.assertFalse(self.handle(self.request("currentness",dict(event=first["publication_event_seq"],
                         snapshot_id="snapshot:1",digest=first["meta"]["digest"])))["context_current"])
    def test_no_renewal(self):
        p = fixture()
        self.advance(10)
        p["meta"].update(snapshot_id="snapshot:2",sequence=2,asOf=self.w,analysisAt=self.w)
        with self.assertRaisesRegex(ValueError,"NO_NEW_CAUSAL_EVIDENCE"):
            self.p.commit_fixture(p)
        self.assertFalse(self.handle()["context_current"])
    def test_original_provider_expiry_equality(self):
        self.advance(15000)
        e=self.handle()
        self.assertEqual(e["reason"],"expired")
        self.assertNotIn("payload",e)
        self.assertEqual(self.handle()["publication_event_seq"],e["publication_event_seq"])
    def test_other_deadlines(self):
        for field,delta in [("completedExpiresAt",500),("providerExpiresAt",30000)]:
            with self.subTest(field=field):
                self.setUp()
                self.advance(1)
                p=fixture()
                p["meta"].update(snapshot_id="snapshot:2",sequence=2,asOf=self.w,analysisAt=self.w,
                                 completedAt=self.w,providerObservedAt=self.w,providerExpiresAt=self.w+30000)
                p["meta"][field]=self.w+delta
                self.p.commit_fixture(p)
                self.advance(min(20000,delta))
                self.assertEqual(self.handle()["reason"],"expired")
    def test_wrong_endpoint_auth_identity_replay(self):
        for patch in [dict(peer="::1"),dict(host="localhost:18765"),dict(origin="https://evil.invalid"),
                      dict(method="GET"),dict(path="/api/state"),dict(path="/b06/v1/projection?secret=x"),
                      dict(content_type="text/plain")]:
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError,"ENDPOINT"):
                self.handle(**patch)
        for change in [dict(identity=dict(IDENTITY,contract="MNQU27")),dict(identity=dict(IDENTITY,metadata_verified=0)),dict(instance_id="wrong"),dict(audience="wrong")]:
            with self.assertRaisesRegex(ValueError,"REQUEST_AUTH"):
                self.handle(self.request(**change))
        body=self.request()
        self.handle(body)
        with self.assertRaisesRegex(ValueError,"REPLAY"):
            self.handle(body)
        q=parse(self.request())
        q["auth"]="0"*64
        with self.assertRaisesRegex(ValueError,"REQUEST_AUTH"):
            self.handle(encoded(q))
    def test_report_history_missing_coverage_and_wrong_contract(self):
        for change in ["report","historical","coverage","contract"]:
            with self.subTest(change=change):
                self.setUp()
                p=fixture()
                if change=="report":p["kind"]="premarket_report"
                elif change=="historical":p["status"]="historical"
                elif change=="coverage":p["readiness"]["prior-day"].update(observed=389,missing=1)
                else:p["meta"]["contract"]="MNQU27"
                with self.assertRaises(ValueError):self.p.commit_fixture(p)
                self.assertFalse(self.handle()["context_current"])
    def test_clock_rollback_and_revoke(self):
        self.w-=1
        with self.assertRaisesRegex(ValueError,"CLOCK_UNCERTAIN"):self.handle()
        self.w+=2
        with self.assertRaisesRegex(ValueError,"CLOCK_UNCERTAIN"):self.handle()
        self.setUp()
        self.p.revoke()
        with self.assertRaisesRegex(ValueError,"AUTH_SESSION"):self.handle()
    def test_pairing_one_use_and_bad_pin(self):
        with self.assertRaisesRegex(ValueError,"PAIRING_CLOSED"):self.p.pairing_offer()
        p=SyntheticProducer(identity=IDENTITY,audience=AUD,port=18765,wall=lambda:self.w,
                            mono=lambda:self.m,fixture_secret=SECRET)
        o=p.pairing_offer()
        t=dict(o,client_nonce=token())
        with self.assertRaisesRegex(ValueError,"PAIRING_PIN"):
            p.pair_fixture(client_nonce=t["client_nonce"],proof=mac(SECRET,t),independently_pinned_key_id="wrong")
        with self.assertRaisesRegex(ValueError,"PAIRING_CLOSED"):p.pairing_offer()
    def test_parser_and_numeric_subset(self):
        for raw in [b'{"x":1,"x":2}',b'{"x":NaN}',b'{"x":1.1}',b'{"x":1e0}',b'x'*65537]:
            with self.assertRaises(ValueError):parse(raw)
        self.assertEqual(canonical({"p":20005.0}), '{"p":20005}')
    def test_rate_and_session_expiry(self):
        for _ in range(16):
            self.handle()
        with self.assertRaisesRegex(ValueError,"RATE_LIMIT"):self.handle()
        self.advance(1000)
        self.assertTrue(self.handle()["context_current"])
        self.advance(299000)
        with self.assertRaisesRegex(ValueError,"AUTH_SESSION"):self.handle()
    def test_monotonic_deadline_independent_of_wall(self):
        self.advance(1)
        p=fixture()
        p["meta"].update(snapshot_id="snapshot:2",sequence=2,asOf=self.w,analysisAt=self.w,
                         completedAt=self.w,providerObservedAt=self.w,providerExpiresAt=self.w+30000)
        self.p.commit_fixture(p)
        self.w+=19950
        self.m+=20000
        self.assertEqual(self.handle()["reason"],"expired")
    def test_empty_projection_denied(self):
        p=fixture()
        p["lines"]=[]
        p["states"]={}
        p["unavailable"].append("prior-day")
        p["readiness"]["prior-day"]=dict(status="unavailable",expected=0,observed=0,missing=0)
        with self.assertRaisesRegex(ValueError,"CATEGORIES"):self.p.commit_fixture(p)
        self.assertFalse(self.handle()["context_current"])
    def test_pairing_expiry_and_wrong_target(self):
        p=SyntheticProducer(identity=IDENTITY,audience=AUD,port=18765,wall=lambda:self.w,
                            mono=lambda:self.m,fixture_secret=SECRET,pairing_ms=10)
        self.advance(10)
        with self.assertRaisesRegex(ValueError,"PAIRING_CLOSED"):p.pairing_offer()
        e=self.handle()
        bad=self.handle(self.request("currentness",dict(event=e["publication_event_seq"],
                        snapshot_id=e["meta"]["snapshot_id"],digest="0"*64)))
        self.assertEqual(bad["reason"],"superseded")
        self.assertNotIn("payload",bad)
    def test_python_node_golden_and_actual_signature(self):
        g=json.loads((HERE/"golden.json").read_text())
        self.assertEqual(canonical(g["value"]),g["canonical"])
        pub=serialization.load_der_public_key(base64.b64decode(g["public_key"]))
        s=base64.b64decode(g["signature"])
        pub.verify(utils.encode_dss_signature(int.from_bytes(s[:32],"big"),int.from_bytes(s[32:],"big")),
                   encoded(g["value"]),ec.ECDSA(hashes.SHA256()))
        subprocess.run(["node",str(HERE/"verify.mjs"),"--stdin"],check=True,
                       input=json.dumps(dict(envelope=self.handle(),public_key=self.p.public_key)),text=True)

class Contract(unittest.TestCase):
    """Contract v2 regressions (B06 integration)."""
    setUp, advance = Protocol.setUp, Protocol.advance
    request, handle = Protocol.request, Protocol.handle
    def current(self, e):
        return dict(event=e["publication_event_seq"],snapshot_id=e["meta"]["snapshot_id"],digest=e["meta"]["digest"])
    def test_v2_readiness_published_at_and_stable_payload_expiry(self):
        first = self.handle()
        self.advance(10)
        second = self.handle()
        self.assertEqual(first["schema_version"],2)
        self.assertEqual(first["readiness"],"context_ready_analysis_pending")
        self.assertEqual(first["meta"]["publishedAt"],first["meta"]["issuedAt"])
        self.assertEqual(first["payload"],second["payload"])
        self.assertEqual(second["payload"]["expiresAt"],second["meta"]["originalExpiresAt"])
        self.assertEqual(second["response"]["expiresAt"],T+1010)
    def test_revision_has_own_published_at(self):
        self.advance(100)
        p = fixture()
        p["status"]="ready"
        p["meta"].update(snapshot_id="snapshot:2",revision=1,sequence=2,supersedes_id="snapshot:1",analysisAt=self.w)
        self.p.commit_fixture(p)
        e = self.handle()
        self.assertEqual(e["readiness"],"full_analysis_ready")
        self.assertEqual((e["meta"]["issuedAt"],e["meta"]["analysisAt"],e["meta"]["publishedAt"]),(T,T+100,T+100))
    def test_original_lease_is_accepted_never_extended(self):
        p = SyntheticProducer(identity=IDENTITY,audience=AUD,port=18765,wall=lambda:self.w,
                              mono=lambda:self.m,fixture_secret=SECRET)
        self.advance(5000)
        original = dict(issuedAt=T,serverLeaseExpiresAt=T+20000,monotonicDeadline=1000+20000)
        p.commit_fixture(fixture(),original=original)
        self.assertEqual(p._current["meta"]["issuedAt"],T)
        self.assertEqual(p._current["meta"]["publishedAt"],T+5000)
        self.assertEqual(p._current["meta"]["serverLeaseExpiresAt"],T+20000)
        for bad in [dict(original,serverLeaseExpiresAt=T+20001),dict(original,issuedAt=T+5001),
                    dict(original,monotonicDeadline=self.m+20001),dict(original,serverLeaseExpiresAt=T+5000),{}]:
            q = SyntheticProducer(identity=IDENTITY,audience=AUD,port=18765,wall=lambda:self.w,
                                  mono=lambda:self.m,fixture_secret=SECRET)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"ORIGINAL_LEASE|EXPIRED"):
                q.commit_fixture(fixture(),original=bad)
            self.assertIsNone(q._current)
    def test_currentness_budget_covers_one_recheck_per_boundary(self):
        target = self.current(self.handle())
        for _ in range(320):
            self.assertTrue(self.handle(self.request("currentness",target))["context_current"])
        with self.assertRaisesRegex(ValueError,"RATE_LIMIT"):
            self.handle(self.request("currentness",target))
        self.advance(1000)
        self.assertTrue(self.handle(self.request("currentness",target))["context_current"])
    def test_projection_budget_is_unchanged_by_currentness(self):
        target = self.current(self.handle())
        for _ in range(130):
            self.advance(100)
            self.handle(self.request("currentness",target))
        for _ in range(119):
            self.advance(100)
            self.handle()
        self.advance(100)
        with self.assertRaisesRegex(ValueError,"AUTH_SESSION"):
            self.handle()
    def test_malformed_bodies_have_stable_codes(self):
        for raw in [b"not json",b"\xff\xfe",b"["*30000+b"]"*30000,b'{"a":'*5000+b"1"+b"}"*5000]:
            with self.subTest(raw=raw[:12]):
                with self.assertRaises(ValueError) as caught:
                    self.handle(raw)
                self.assertRegex(str(caught.exception),r"^[A-Z_]{1,40}$")
    def test_error_body_is_stable_and_carries_no_authority(self):
        args = dict(peer="127.0.0.1",host="127.0.0.1:18765",origin=AUD,method="POST",
                    path="/b06/v1/projection",content_type="application/json")
        self.assertEqual(self.p.respond_fixture(body=b"not json",**args),
                         dict(schema_version=2,purpose="projection_error",error="MALFORMED_REQUEST"))
        self.assertTrue(self.p.respond_fixture(body=self.request(),**args)["context_current"])
    def test_response_is_capped_at_original_expiry(self):
        self.advance(14500)
        e = self.handle()
        self.assertTrue(e["context_current"])
        self.assertEqual(e["response"]["expiresAt"],T+15000)
        self.assertEqual(e["payload"]["expiresAt"],T+15000)
    def test_provider_and_completed_renewal_rules(self):
        for field, code, patch in [
            ("provider","PROVIDER_RENEWAL",dict(providerObservedAt=None,providerExpiresAt=T+30000)),
            ("completed","COMPLETED_RENEWAL",dict(completedAt=None,completedExpiresAt=T+120000)),
        ]:
            with self.subTest(field=field):
                p0 = SyntheticProducer(identity=IDENTITY,audience=AUD,port=18765,wall=lambda:self.w,
                                       mono=lambda:self.m,fixture_secret=SECRET)
                base = fixture()
                base["meta"].update(completedAt=T-100)
                p0.commit_fixture(base)
                self.advance(10)
                nxt = fixture()
                nxt["meta"].update(snapshot_id="snapshot:2",sequence=2,asOf=self.w,analysisAt=self.w,
                                   providerObservedAt=self.w,completedAt=self.w)
                if field == "provider":
                    nxt["meta"].update(providerObservedAt=T,completedAt=T-50,providerExpiresAt=T+30000)
                else:
                    nxt["meta"].update(completedAt=T-100,completedExpiresAt=T+120000)
                with self.assertRaisesRegex(ValueError,code):
                    p0.commit_fixture(nxt)
    def test_context_status_cannot_carry_structural_content(self):
        for change in ["zones","line","available"]:
            with self.subTest(change=change):
                self.setUp()
                p = fixture()
                if change == "zones":
                    p["unsupported_zones"] = ["zone:1"]
                elif change == "available":
                    p["unavailable"].remove("liquidity")
                else:
                    p["unavailable"].remove("support")
                    p["lines"].append(dict(id="drawing:"+"3"*24,category="support",label="support",price=19990,
                                           color="#d4af37",width=2,style=0))
                    p["states"]["drawing:"+"3"*24] = "active"
                with self.assertRaisesRegex(ValueError,"CONTEXT_STRUCTURAL"):
                    self.p.commit_fixture(p)
                self.assertFalse(self.handle()["context_current"])
    def test_contract_vectors_match_producer(self):
        from make_vectors import build
        def unsigned(x):
            if isinstance(x, dict):
                return {k:unsigned(v) for k,v in x.items() if k != "signature"}
            return [unsigned(v) for v in x] if isinstance(x, list) else x
        stored = json.loads((HERE/"contract_vectors.json").read_text())
        self.assertEqual(unsigned(stored),unsigned(build()))
        subprocess.run(["node",str(HERE/"verify.mjs")],check=True)

if __name__ == "__main__":
    unittest.main()
