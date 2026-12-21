"""Standalone synthetic B06-A protocol, contract v2 (CONTRACT.md). No socket, HTTP server, runtime imports or persistence."""
import base64
import hashlib
import hmac
import json
import re
import secrets
from collections import deque
from copy import deepcopy
from threading import RLock
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

MAX_INT = 2**53-1
MAX_BYTES = 65536
SCHEMA = 2
# Admission. Projection issuance and unauthenticated attempts keep the small bounds. An
# authenticated currentness recheck is needed once per chart mutation (at most 100 creates or
# 200 updates plus 100 removals in one Sync), so it has its own bound.
PROJECTIONS_PER_SECOND, PROJECTIONS_PER_SESSION = 16, 120
CURRENTNESS_PER_SECOND, NONCES_PER_SESSION = 320, 4096
CODE = re.compile(r"[A-Z_]{1,40}", re.ASCII)
CATS = {"prior-day", "london", "overnight", "premarket", "support", "resistance", "liquidity"}
PAIRS = {"prior-day": ("pdh", "pdl"), "london": ("london_high", "london_low"),
         "overnight": ("overnight_high", "overnight_low"), "premarket": ("pmh", "pml")}
IDENTITY = "symbol namespace data_source metadata_verified contract contract_id rollover_id session_id trading_date".split()
META = set(IDENTITY + "snapshot_id asOf analysisAt sequence revision supersedes_id providerObservedAt completedAt providerExpiresAt completedExpiresAt".split())
NONCE = re.compile(r"[A-Za-z0-9_-]{22,128}", re.ASCII)
ID = re.compile(r"[A-Za-z0-9_.:/-]{1,160}", re.ASCII)
HEX = re.compile(r"[0-9a-f]{64}", re.ASCII)

def require(ok, code):
    if not ok:
        raise ValueError(code)

def integer(x):
    return type(x) is int and 0 <= x <= MAX_INT

def fields(x, keys):
    return type(x) is dict and set(x) == set(keys.split() if isinstance(keys, str) else keys)

def canonical(x, depth=0):
    """Pinned ASCII/quarter-tick subset of PR4 sorted-key JSON, not general JCS."""
    require(depth <= 8, "DEPTH")
    if x is None or type(x) is bool:
        return json.dumps(x)
    if type(x) is str:
        require(len(x) <= 512 and all(32 <= ord(c) <= 126 for c in x), "STRING")
        return json.dumps(x, ensure_ascii=True)
    if type(x) is int:
        require(abs(x) <= MAX_INT, "NUMBER")
        return str(x)
    if type(x) is float:
        require(abs(x) <= 1000000 and x*4 == int(x*4), "NUMBER")
        return str(int(x)) if x.is_integer() else str(x)
    if type(x) is list:
        require(len(x) <= 100, "ARRAY")
        return "[" + ",".join(canonical(v, depth+1) for v in x) + "]"
    require(type(x) is dict and len(x) <= 100 and all(type(k) is str for k in x), "OBJECT")
    return "{" + ",".join(canonical(k, depth+1)+":"+canonical(x[k], depth+1) for k in sorted(x)) + "}"

def encoded(x):
    b = canonical(x).encode("ascii")
    require(len(b) <= MAX_BYTES, "SIZE")
    return b

def parse(raw):
    require(type(raw) is bytes and len(raw) <= MAX_BYTES, "SIZE")
    def pairs(items):
        d = {}
        for k, v in items:
            require(k not in d, "DUPLICATE_KEY")
            d[k] = v
        return d
    def bad(_):
        raise ValueError("NUMBER")
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=pairs, parse_constant=bad)
    except RecursionError:
        raise ValueError("MALFORMED_REQUEST") from None
    except ValueError as error:
        if CODE.fullmatch(str(error)):
            raise
        raise ValueError("MALFORMED_REQUEST") from None
    require(raw == encoded(value), "NONCANONICAL_REQUEST")
    return value

def digest(x):
    return hashlib.sha256(encoded(x)).hexdigest()

def mac(key, x):
    return hmac.new(key, encoded(x), hashlib.sha256).hexdigest()

def matches(pattern, x):
    return type(x) is str and pattern.fullmatch(x) is not None

def token():
    return secrets.token_urlsafe(24)

def signature(key, obj):
    r, s = utils.decode_dss_signature(key.sign(encoded(obj), ec.ECDSA(hashes.SHA256())))
    return base64.b64encode(r.to_bytes(32, "big")+s.to_bytes(32, "big")).decode("ascii")

def validate_projection(p, identity):
    # An already-validated fixture projection from the canonical-context adapter,
    # never from an HTTP request, report, history import or arbitrary file.
    require(fields(p, "kind status meta lines states unavailable unsupported_zones readiness"), "PROJECTION_FIELDS")
    require(p["kind"] == "canonical_context" and p["status"] in
            ("context_ready_analysis_pending", "ready"), "NOT_CURRENT_CONTEXT")
    m = p["meta"]
    require(fields(m, META) and all(m[k] == identity[k] and type(m[k]) is type(identity[k]) for k in IDENTITY), "IDENTITY")
    require(m["symbol"] == "MNQ" and re.fullmatch(r"MNQ[HMUZ][0-9]{2}", m["contract"])
            and (m["contract_id"] == "SYNTH:MNQ:"+m["contract"] or (m["contract"] == "MNQZ26" and m["contract_id"] == "SYNTH:MNQ:2026-12")) and
            m["namespace"] == m["data_source"] == "synthetic" and m["metadata_verified"] is False, "SYNTHETIC_ONLY")
    require(all(matches(ID, m[k]) for k in ("snapshot_id", "session_id", "rollover_id"))
            and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", m["trading_date"]), "SCOPE")
    require(all(integer(m[k]) for k in ("asOf", "analysisAt", "sequence", "revision",
            "providerObservedAt", "completedAt", "providerExpiresAt", "completedExpiresAt"))
            and m["sequence"] > 0 and m["completedAt"] <= m["providerObservedAt"] <= m["asOf"] <= m["analysisAt"]
            and m["providerObservedAt"] < m["providerExpiresAt"]
            and m["completedAt"] < m["completedExpiresAt"], "CLOCKS")
    require((m["revision"] == 0 and m["supersedes_id"] is None) or
            (m["revision"] > 0 and matches(ID, m["supersedes_id"]) and m["supersedes_id"] != m["snapshot_id"]), "REVISION")
    require(p["status"] != "context_ready_analysis_pending" or m["revision"] == 0, "CONTEXT_REVISION")
    lines, states, unavailable, zones = (p[k] for k in ("lines", "states", "unavailable", "unsupported_zones"))
    require(type(lines) is list and 0 < len(lines) <= 100 and type(states) is dict
            and type(unavailable) is list and all(type(c) is str and c in CATS for c in unavailable)
            and len(set(unavailable)) == len(unavailable)
            and type(zones) is list and all(matches(ID, z) for z in zones)
            and len(set(zones)) == len(zones), "CATEGORIES")
    ids = set()
    for l in lines:
        require(fields(l, "id category label price color width style"), "LINE_FIELDS")
        i, c, price = l["id"], l["category"], l["price"]
        require(matches(re.compile(r"drawing:[0-9a-f]{24}"), i) and i not in ids and i not in zones
                and c in CATS and c not in unavailable and type(price) in (int,float)
                and 0 < price <= 1000000 and price*4 == int(price*4)
                and matches(re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._:/()+-]{0,59}"), l["label"])
                and matches(re.compile(r"#[0-9a-f]{6}"), l["color"])
                and type(l["width"]) is int and 1 <= l["width"] <= 4
                and type(l["style"]) is int and l["style"] in (0,1,2)
                and states.get(i) in ("active","final","developing","untouched","approached","mitigated"), "LINE")
        ids.add(i)
    require(set(states) == ids and fields(p["readiness"], PAIRS), "READINESS")
    for cat, labels in PAIRS.items():
        r = p["readiness"][cat]
        require(fields(r, "status expected observed missing") and r["status"] in ("final","developing","unavailable")
                and all(integer(r[k]) for k in ("expected","observed","missing"))
                and r["observed"]+r["missing"] == r["expected"], "COVERAGE")
        group = [l for l in lines if l["category"] == cat]
        if r["status"] == "unavailable":
            require(not group and cat in unavailable, "UNAVAILABLE_PAIR")
        else:
            state = r["status"]
            names = [v+(" developing" if state == "developing" else "") for v in labels]
            require(cat not in unavailable and r["expected"] > 0 and r["missing"] == 0 and len(group) == 2
                    and {l["label"] for l in group} == set(names)
                    and all(states[l["id"]] == state and l["style"] == (2 if state == "developing" else 0) for l in group), "PAIR")
            by_name = {l["label"]: l["price"] for l in group}
            require(by_name[names[0]] >= by_name[names[1]], "INVERTED_PAIR")
    if p["status"] == "context_ready_analysis_pending":
        require({"support","resistance","liquidity"} <= set(unavailable) and not zones, "CONTEXT_STRUCTURAL")
    encoded(p)

class SyntheticProducer:
    """In-process protocol model, deliberately not a live producer adapter.

    Caller supplies synthetic UTC/monotonic milliseconds and an owner-side
    fixture secret. No method binds a port or accepts provider/live input.
    """
    def __init__(self, *, identity, audience, port, wall, mono, fixture_secret,
                 lease_ms=20000, response_ms=1000, pairing_ms=60000, session_ms=300000):
        require(fields(identity, IDENTITY) and isinstance(fixture_secret, bytes) and len(fixture_secret) == 32
                and type(port) is int and 1024 <= port <= 65535 and
                matches(re.compile(r"chrome-extension://[a-p]{32}"), audience), "CONFIG")
        require(all(integer(x) and x > 0 for x in (lease_ms,response_ms,pairing_ms,session_ms))
                and lease_ms <= 20000 and response_ms <= 1000, "BOUNDS")
        self._identity, self._audience = deepcopy(identity), audience
        self._host = "127.0.0.1:"+str(port)
        self._wall, self._mono = wall, mono
        self._anchor = self._last = (wall(), mono())
        self._clock_bad = False
        self._lease, self._response = lease_ms, response_ms
        self._session_ms = session_ms
        self._pair_end = self._anchor[1]+pairing_ms
        self._key = ec.generate_private_key(ec.SECP256R1())
        self.public_key = base64.b64encode(self._key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode("ascii")
        self.key_id = hashlib.sha256(base64.b64decode(self.public_key)).hexdigest()
        self.instance_id = token()
        self._challenge, self._secret = token(), fixture_secret
        self._auth = None
        self._auth_end = 0
        self._used = set()
        self._admission = deque()
        self._rechecks = deque()
        self._projections = 0
        self._snapshot_ids = set()
        self._event, self._current, self._prior = 0, None, None
        self._reason = "unavailable"
        self._mono_end = 0
        self._lock = RLock()

    def _now(self):
        w, m = self._wall(), self._mono()
        a, b = self._anchor
        last_w, last_m = self._last
        if (self._clock_bad or not integer(w) or not integer(m) or w < last_w or m < last_m
                or abs((w-a)-(m-b)) > 250):
            self._clock_bad = True
            self.invalidate("blocked")
            raise ValueError("CLOCK_UNCERTAIN")
        self._last = (w,m)
        return w,m

    def pairing_offer(self):
        with self._lock:
            _, m = self._now()
            if m >= self._pair_end:
                self._secret = None
            require(self._secret is not None, "PAIRING_CLOSED")
            return dict(instance_id=self.instance_id, key_id=self.key_id, public_key=self.public_key,
                        audience=self._audience, server_nonce=self._challenge, purpose="b06-fixture-pair-v1")

    def pair_fixture(self, *, client_nonce, proof, independently_pinned_key_id):
        with self._lock:
            offer = self.pairing_offer()
            _, m = self._now()
            secret, self._secret = self._secret, None  # one attempt; failed proof burns offer
            require(independently_pinned_key_id == self.key_id and matches(NONCE, client_nonce), "PAIRING_PIN")
            transcript = dict(offer, client_nonce=client_nonce)
            require(matches(HEX, proof) and hmac.compare_digest(proof, mac(secret, transcript)), "PAIRING_AUTH")
            self._auth = bytes.fromhex(mac(secret, dict(transcript, purpose="b06-fixture-request-key-v1")))
            self._auth_end = m+self._session_ms
            return dict(transcript, signature=signature(self._key, transcript))

    def revoke(self):
        with self._lock:
            self._auth = self._secret = None
            self._used.clear()

    def invalidate(self, reason="invalidated"):
        with self._lock:
            require(reason in ("invalidated","expired","blocked","unavailable"), "REASON")
            if self._current is not None or self._reason != reason or self._event == 0:
                self._event += 1
            self._current, self._reason = None, reason

    def commit_fixture(self, projection, original=None):
        """Atomic fixture commit; invalid input withholds previous current state.

        original, for a new cutoff only, is the lease the publication already has
        (issuedAt, serverLeaseExpiresAt, monotonicDeadline). It is never extended.
        """
        with self._lock:
            try:
                p = deepcopy(projection)
                validate_projection(p, self._identity)
                now, mono = self._now()
                m = p["meta"]
                old = self._prior
                require(m["analysisAt"] <= now, "FUTURE")
                if m["revision"]:
                    require(original is None, "ORIGINAL_LEASE")
                    require(old is not None and self._current is not None and
                            m["supersedes_id"] == old["meta"]["snapshot_id"] and
                            m["revision"] == old["meta"]["revision"]+1 and
                            m["sequence"] > old["meta"]["sequence"] and
                            m["analysisAt"] >= old["meta"]["analysisAt"] and
                            all(m[k] == old["meta"][k] for k in ("asOf","providerObservedAt","completedAt",
                                  "providerExpiresAt","completedExpiresAt")), "REVISION_ORDER")
                    issued, lease = old["meta"]["issuedAt"], old["meta"]["serverLeaseExpiresAt"]
                else:
                    if old is not None:
                        o = old["meta"]
                        require(m["sequence"] > o["sequence"] and m["asOf"] > o["asOf"]
                                and m["analysisAt"] >= o["analysisAt"] and
                                m["providerObservedAt"] >= o["providerObservedAt"] and m["completedAt"] >= o["completedAt"]
                                and (m["providerObservedAt"] > o["providerObservedAt"] or m["completedAt"] > o["completedAt"]),
                                "NO_NEW_CAUSAL_EVIDENCE")
                        require(m["providerObservedAt"] != o["providerObservedAt"] or m["providerExpiresAt"] == o["providerExpiresAt"],
                                "PROVIDER_RENEWAL")
                        require(m["completedAt"] != o["completedAt"] or m["completedExpiresAt"] == o["completedExpiresAt"],
                                "COMPLETED_RENEWAL")
                    if original is None:
                        issued, lease, mono_end = now, now+self._lease, mono+self._lease
                    else:
                        require(fields(original, "issuedAt serverLeaseExpiresAt monotonicDeadline")
                                and all(integer(v) for v in original.values()), "ORIGINAL_LEASE")
                        issued, lease, mono_end = (original[k] for k in
                                                   ("issuedAt", "serverLeaseExpiresAt", "monotonicDeadline"))
                        require(m["analysisAt"] <= issued <= now and 0 < lease-issued <= self._lease
                                and mono_end-mono <= min(self._lease, lease-now+250), "ORIGINAL_LEASE")
                    self._mono_end = mono_end
                require(len(self._snapshot_ids) < 10000 and m["snapshot_id"] not in self._snapshot_ids, "DUPLICATE_OR_EXHAUSTED_SNAPSHOT_IDS")
                expiry = min(lease, m["providerExpiresAt"], m["completedExpiresAt"])
                require(now < expiry and mono < self._mono_end, "EXPIRED")
                m.update(issuedAt=issued, publishedAt=now, serverLeaseExpiresAt=lease, originalExpiresAt=expiry)
                readiness = ("full_analysis_ready" if p["status"] == "ready"
                             else "context_ready_analysis_pending")
                q = dict(meta=m, payload=dict(version=1,source="synthetic",contract=m["contract"],
                         issuedAt=issued,expiresAt=expiry,lines=p["lines"]), readiness=readiness, states=p["states"],
                         unavailable=p["unavailable"],unsupported_zones=p["unsupported_zones"])
                m["digest"] = digest(q)  # immutable original payload; no response deadline/nonce
                self._current = self._prior = deepcopy(q)
                self._snapshot_ids.add(m["snapshot_id"])
                self._event += 1
                self._reason = "current"
            except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                self.invalidate("blocked")
                raise

    def respond_fixture(self, **request):
        """handle_fixture with refusals in the pinned unsigned error form."""
        try:
            return self.handle_fixture(**request)
        except ValueError as error:
            code = str(error)
            return dict(schema_version=SCHEMA, purpose="projection_error",
                        error=code if CODE.fullmatch(code) else "MALFORMED_REQUEST")

    def handle_fixture(self, *, peer, host, origin, method, path, content_type, body):
        """Mock endpoint dispatch. Metadata supplied by harness, not real HTTP."""
        with self._lock:
            require(peer == "127.0.0.1" and host == self._host and origin == self._audience
                    and method == "POST" and path == "/b06/v1/projection"
                    and content_type == "application/json", "ENDPOINT")
            now, mono = self._now()
            for window in (self._admission, self._rechecks):
                while window and mono-window[0] >= 1000:
                    window.popleft()
            require(len(self._admission) < PROJECTIONS_PER_SECOND, "RATE_LIMIT")
            self._admission.append(mono)
            if mono >= self._auth_end or len(self._used) >= NONCES_PER_SESSION:
                self._auth = None
            require(self._auth is not None, "AUTH_SESSION")
            req = parse(body)
            require(fields(req, "purpose instance_id audience nonce identity operation target auth"), "REQUEST_FIELDS")
            proof = req.pop("auth")
            require(req["purpose"] == "b06-fixture-request-v1" and req["instance_id"] == self.instance_id
                    and req["audience"] == self._audience and fields(req["identity"], IDENTITY)
                    and all(req["identity"][k] == self._identity[k] and type(req["identity"][k]) is type(self._identity[k]) for k in IDENTITY)
                    and matches(NONCE, req["nonce"]) and matches(HEX, proof)
                    and hmac.compare_digest(proof, mac(self._auth, req)), "REQUEST_AUTH")
            require(req["nonce"] not in self._used, "REPLAY")
            self._used.add(req["nonce"])
            op, target = req["operation"], req["target"]
            require((op == "projection" and target is None) or
                    (op == "currentness" and fields(target, "event snapshot_id digest")
                     and integer(target["event"]) and matches(ID,target["snapshot_id"]) and matches(HEX,target["digest"])), "OPERATION")
            if op == "currentness":
                self._admission.pop()  # authenticated: counted in its own window
                require(len(self._rechecks) < CURRENTNESS_PER_SECOND, "RATE_LIMIT")
                self._rechecks.append(mono)
            else:
                require(self._projections < PROJECTIONS_PER_SESSION, "AUTH_SESSION")
                self._projections += 1
            if self._current and (now >= self._current["meta"]["originalExpiresAt"] or mono >= self._mono_end):
                self.invalidate("expired")
            if self._event == 0:
                self.invalidate("unavailable")
            q = self._current
            reason = self._reason
            if q is not None and op == "currentness" and target != dict(
                    event=self._event,snapshot_id=q["meta"]["snapshot_id"],digest=q["meta"]["digest"]):
                q, reason = None, "superseded"
            end = min(now+self._response, q["meta"]["originalExpiresAt"]) if q else now+self._response
            env = dict(schema_version=SCHEMA,purpose="current_contextual_projection",issuer="synthetic-assistant",
                       key_id=self.key_id,instance_id=self.instance_id,audience=self._audience,
                       publication_event_seq=self._event,request_nonce=req["nonce"],context_current=q is not None,
                       reason=reason,response=dict(at=now,expiresAt=end))
            if q:
                env.update(deepcopy(q))  # payload.expiresAt stays the original bound
            env["signature"] = signature(self._key,env)
            return env
