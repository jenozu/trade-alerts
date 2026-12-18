# B06-A / P04-C — standalone authenticated producer protocol (synthetic)
 
**Preparation only.** No live adapter, HTTP listener, real pairing, provider, chart,
runtime, manifest, workflow or dependency changes. No acceptance/merge. The
accepted B01 head 43d30e93ed7c4ce343d507702d17c4b67d69317a is a review base only.
The corrected B02 checkpoint must be explicitly pinned by the coordinator before
any runtime adapter is written. This directory can be cherry-picked after review.

## Contract version 2

[CONTRACT.md](CONTRACT.md) is the current wire contract and overrides the version 1 descriptions
below (envelope fields, payload expiry, admission bounds, the PR4 revision blocker). Golden
vectors: `python preparation/b06_a/make_vectors.py`.

## Source pins
- [Approved B06 owner handoff](https://github.com/jenozu/trade-brain/blob/main/70-Project-State/B06%20Owner%20Design%20Decisions%20and%20Implementation%20Handoff.md), blob b903a8aa128c7b52e0d7fc2708d8157ebd0cdb06.
- [Original preparation PR6](https://github.com/jenozu/trade-brain/pull/6) 3e373e85d9869bc6c032e121ae9c5cabdd8619d7.
- [Trade Alerts PR48](https://github.com/jenozu/trade-alerts/pull/48) a8079838012f9390a58c854e969a1c6ded2aeb75; read B02_INDEPENDENT_READINESS, contextual_runtime and Publication.
- [Topstep PR4](https://github.com/jenozu/topstep/pull/4) fd1b14fa6a4592a7c13013ca9941316f2b7e0db6; read publication-envelope.js, contextual.py, mock-sync.js, fixture and handoff. PR4's old auto-clear and durable final prices are NOT approved; B06-B owns correction.

## Cross-language proposal (not approved exact protocol)
The mock endpoint models POST to literal 127.0.0.1, one configured port, exact
/b06/v1/projection, exact Host, origin matching a configured chrome-extension ID,
application/json, no query, no general API. No socket is created. Future actual
HTTP implementation must independently verify peer, bind address, single Host/
Origin header, request length before parsing, reject redirects, preflight only
configured origin/headers, impose unauthenticated rate limits and concurrent
request limits. The model serializes calls, caps body at 64 KiB and accepts at
most 120 authenticated nonces per ephemeral session; no eviction/replay window.
It also admits at most 16 exact-endpoint attempts per rolling 1 s, including
failed authentication, and at most 10,000 distinct committed snapshot IDs per
instance. These are synthetic bounds, not production admission policy.
Port 18765, 60 s pairing, 5 min session, 1 s response and 250 ms clock drift
tolerance are synthetic design proposals, NOT approved deployment settings.
20 s is the existing original server lease cap, never increased.

Mock pairing offer: instance_id, key_id (SHA256 of DER SPKI), public_key (base64
SPKI), audience, server_nonce, purpose=b06-fixture-pair-v1. Independent local
UI pin required; fixture secret is 32 random bytes in real design (tests use a
known fixture constant only). Client sends unique nonce and HMAC-SHA256 hex over
offer + client_nonce; no reusable secret sent. One attempt burns offer, even
wrong pin/proof. Producer signs that transcript using P-256; client checks
pinned key and response signature before sending any request. Derived request
key is HMAC over same transcript with purpose=b06-fixture-request-key-v1.
No storage; revoke/restart invalidates session; no actual owner UI or pairing.
A same-user compromised OS/browser or code reading memory is out of scope.

Request exact fields: purpose=b06-fixture-request-v1, instance_id, audience,
nonce, identity, operation, target, auth. identity is all nine PR4 identity
fields; operation projection requires null target, currentness requires exact
event, snapshot_id, digest of previously received publication. auth is HMAC
hex of canonical object excluding auth. No provider query or mutation.
Authenticated response uses PR4 exact header and current/noncurrent field sets;
signature is standard base64 of 64-byte IEEE P1363 r||s, ECDSA P-256/SHA256
over canonical object excluding signature. key_id is never a substitute for
independently pinned public key. Currentness uses a fresh nonce and exact
target; a newer publication or invalidation returns signed noncurrent,
without meta/payload/lines. Consumer must bind nonce to request and check all
clocks/identity/watermark, then recheck close to every awaited mutation boundary.
No reusable permit. Noncurrent is never authority to clear. Explicit owner Sync
and independently inspected scope remain consumer responsibilities.

Encoding: ASCII printable strings only, ASCII sorted keys, compact JSON,
null/boolean, safe integers, exact quarter-point numbers (absolute <=1e6);
integral float serialized as integer. Reject duplicate keys in request parser,
nonfinite/unsupported numbers and excessive depth/size. Request bytes must
exactly equal the canonical encoding; reject noncanonical numeric spellings. This is a restricted
PR4 canonical subset, not a claim of general RFC 8785 implementation.
Production consumer must reject duplicates on raw response, enforce same
bounds, compare pinned SPKI and use WebCrypto equivalent; verify.mjs is an
offline Node reference, not browser production code. golden.json is a fixed
synthetic public key/signature vector (known test-only private scalar 1, never
used by producer); test also passes freshly signed Python envelope to Node.

## Publication and expiry semantics
Trusted internal adapter must validate atomic canonical snapshot + matching
observed sidecar and readiness, exact contract and lifecycle, canonical drawing
IDs, complete observed session coverage, fresh provider, completed bar and
validated structural selections for same cutoff. The standalone model consumes
only synthetic projections and verifies a minimal pair/count/line shape;
it cannot prove the original bar coverage or stable drawing derivation.
The readiness counts here are synthetic adapter inputs, not market evidence.
No source relabeling; historical and informational B01/B03 reports cannot enter.
Context rev0 can contain validated session pairs with structural unavailable;
no strategy gate or entry actionable flag. An empty projection is noncurrent,
not authority to remove existing lines. Structural selection for full
fixture is assumed prevalidated by the adapter; unsupported zones remain IDs.
Wire retains PR4 exact fields (no readiness member); detailed readiness summary
would need an explicitly coordinated version change, not a silently extra field.

Original issuedAt, serverLeaseExpiresAt, providerExpiresAt, completedExpiresAt
are epoch ms; originalExpiresAt=min(all three). Original monotonic server lease
is checked independently. Revision retains original issuedAt and deadlines;
same-cutoff parent, higher sequence and incremented revision required. A new
rev0 requires a later cutoff and new provider receipt or completed candle;
unchanged individual observations cannot get extended deadlines. Failed
publication invalidates prior current state. Expiry equality invalidates once;
no GET/heartbeat/revision renews. Clock rollback or drift >250 ms permanently
withholds in this instance. Event watermark increments on commit/invalidation,
not on response. Exact scope fixed per instance in model; rollover needs new
owner inspection/pairing and producer invalidation in integration.
Digest is SHA256 of canonical original projection including original payload
expiry, excluding digest itself, response and nonce; signature is provenance.
Payload response expiry is shortened, never part of stable digest; consumer
must retain earlier shorter bound for same publication. Response expiry is
min(original deadline, response time+1s). Invalidation can race across processes
after a permit; no claim of distributed atomicity.

**Compatibility blocker:** PR4 mock meta validator requires analysisAt <=
issuedAt, but a later same-cutoff revision can complete after original issuedAt.
This model preserves original issuedAt and permits later analysisAt only on
validated revision. B06-B/C must agree on a versioned interpretation (or add
separate original issued time with explicit schema revision) and tests before
integration. PR4 also rejects first-seen rev1 (unknown parent): keep that guard
until reviewed recovery/lineage mechanism; do not bypass. PR4 payload.source
remains synthetic; actual live discriminator and exact identity mapping await
review. Consumer proof of frozen final values and journal privacy are B06-B;
this model is not a drawing controller. B06-C owns client UI and manifest.

## Verification
Run from repository root:
    python -m pip install -r preparation/b06_a/requirements.txt
    python -m unittest discover -s preparation/b06_a -p 'test_*.py' -v
    node preparation/b06_a/verify.mjs

No real provider, browser, chart, HTTP, or installed permissions needed. Test
vectors use fabricated price levels and simulated clocks. Tests cover context
only, report/history rejection, wrong identity/auth/endpoint, nonce replay,
original provider/completed/server deadlines and revision, no evidence renewal,
invalidation, rollback, revocation, one-use pin, parser, cross-language signature.
Remaining: real B02 canonical validation/immutable UTC metadata under writer
lock, authoritative provider and completed deadlines, live source discriminator,
exact clock health and monotonic integration, request admission/rate limiting,
consumer verification of signed noncurrent/permit and receipt clocks, full
integrated B07 negative cases, browser WebCrypto, privacy/final-freeze and B08
actual approvals. This checkpoint does not certify readiness or production security.

## Local verification evidence (version 1)
2026-12-17: Python unittest standalone suite **15 passed**, including Node
v22.16.0 verification of a fixed Python golden signature and a freshly signed
Python envelope (tampered nonce/event rejected). Cryptography 46.0.4. No socket
or provider access. Tested code blob hashes:
- producer.py: 841e91073bb492ae2d5ecd9e57421ed8327f0cdb
- test_protocol.py: 32a0f2364e873d23dbcc219e3b8ea535361608b6
- verify.mjs: 1bc91f7b41420744dc211fc640a4a47bea651928
- golden.json: 81206d1a60671432b1a18e36f27846bdb0fd6eb2
Existing pytest.ini scopes default collection to tests/, so this standalone
suite uses explicit unittest discovery. No hosted workflow changes; no full
repository tests or browser/extension integration claimed. Exact-head CI not
required for this preparation but must be completed at the integrated checkpoint.
