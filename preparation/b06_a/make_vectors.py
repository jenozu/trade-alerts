"""Write contract_vectors.json from the producer. Synthetic test key (private scalar 1) only.

    python preparation/b06_a/make_vectors.py

Everything except the ECDSA signatures is deterministic.
"""
import base64
import hashlib
import json
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from producer import SyntheticProducer, mac, parse, encoded
from test_protocol import AUD, IDENTITY, SECRET, T, fixture

def build():
    clock = dict(w=T, m=1000)
    p = SyntheticProducer(identity=IDENTITY, audience=AUD, port=18765, wall=lambda: clock["w"],
                          mono=lambda: clock["m"], fixture_secret=SECRET)
    p._key = ec.derive_private_key(1, ec.SECP256R1())  # test-only override
    der = p._key.public_key().public_bytes(serialization.Encoding.DER,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    p.public_key, p.key_id = base64.b64encode(der).decode("ascii"), hashlib.sha256(der).hexdigest()
    p.instance_id, p._challenge = "instance:vector:1", "server-nonce-vector-000001"
    offer = p.pairing_offer()
    client_nonce = "client-nonce-vector-000001"
    transcript = dict(offer, client_nonce=client_nonce)
    proof = mac(SECRET, transcript)
    signed = p.pair_fixture(client_nonce=client_nonce, proof=proof, independently_pinned_key_id=p.key_id)
    auth = bytes.fromhex(mac(SECRET, dict(transcript, purpose="b06-fixture-request-key-v1")))
    requests, envelopes = [], []

    def advance(ms):
        clock["w"] += ms
        clock["m"] += ms

    def exchange(name, operation="projection", target=None, keep=True):
        nonce = ("request-nonce-" + name).ljust(32, "0")
        port = dict(request_nonce=nonce, audience=AUD, instance_id=p.instance_id, identity=IDENTITY,
                    operation=operation, target=target)
        body = dict(purpose="b06-fixture-request-v1", instance_id=p.instance_id, audience=AUD, nonce=nonce,
                    identity=IDENTITY, operation=operation, target=target)
        wire = encoded(dict(body, auth=mac(auth, body)))
        parse(wire)
        env = p.handle_fixture(peer="127.0.0.1", host="127.0.0.1:18765", origin=AUD, method="POST",
                               path="/b06/v1/projection", content_type="application/json", body=wire)
        requests.append(dict(name=name, port=port, wire=wire.decode("ascii")))
        envelopes.append(dict(name=name, now=clock["w"], value=env))
        return env

    p.commit_fixture(fixture())
    first = exchange("context")
    target = dict(event=first["publication_event_seq"], snapshot_id=first["meta"]["snapshot_id"],
                  digest=first["meta"]["digest"])
    advance(10)
    exchange("currentness", "currentness", target)
    exchange("superseded", "currentness", dict(target, digest="0"*64))
    advance(90)
    revision = fixture()
    revision["status"] = "ready"
    revision["meta"].update(snapshot_id="snapshot:2", revision=1, sequence=2,
                            supersedes_id="snapshot:1", analysisAt=clock["w"])
    p.commit_fixture(revision)
    exchange("revision")
    p.invalidate()
    exchange("invalidated", "currentness", target)
    error = p.respond_fixture(peer="127.0.0.1", host="127.0.0.1:18765", origin=AUD, method="POST",
                              path="/b06/v1/projection", content_type="application/json", body=b"not json")
    return dict(note="Synthetic contract v2 vectors. Test key and secret only.", identity=IDENTITY,
                pairing=dict(offer=offer, client_nonce=client_nonce, secret_hex=SECRET.hex(), proof=proof,
                             signed_transcript=signed),
                requests=requests, envelopes=envelopes, error=dict(value=error))

if __name__ == "__main__":
    Path(__file__).with_name("contract_vectors.json").write_bytes(
        (json.dumps(build(), indent=1, sort_keys=True) + "\n").encode("ascii"))
