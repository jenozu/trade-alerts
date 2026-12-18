# B06 producer/consumer contract, version 2 (synthetic candidate)

Status: integration candidate awaiting independent review. Not accepted, not activated.
Scope: B06-A producer (`producer.py`), Topstep consumers (`p04/publication-envelope.js`,
`p04/mock-sync.js`, `p04/b06c/`). Authority: Trade Brain "B06 Owner Design Decisions and
Implementation Handoff" (D01 to D06). Where this document and that one differ, that one wins.
Conformance vectors: `contract_vectors.json` (`make_vectors.py` writes them, `verify.mjs` and the
Topstep suite check them; both repositories hold an identical copy). Version 1 is rejected.

## Types

- Times: integer milliseconds since the Unix epoch. `trading_date`: `YYYY-MM-DD`.
- Encoding: canonical JSON, printable ASCII, sorted keys, no whitespace, at most depth 8 and
  64 KiB, numbers are safe integers or exact quarter points up to 1e6.
- Signature: ECDSA P-256 with SHA-256 over the canonical object without `signature`; 64-byte
  r||s, base64. `key_id` is the hex SHA-256 of the DER SPKI and is pinned independently. A digest
  is never provenance.

## Pairing and request (synthetic form)

- Offer: `instance_id key_id public_key audience server_nonce purpose=b06-fixture-pair-v1`.
  `audience` is `chrome-extension://[a-p]{32}`.
- Client proof: HMAC-SHA256 hex of offer plus `client_nonce`, under a 32-byte secret. One attempt.
  The producer returns the same transcript, signed. Request key: HMAC of the transcript with
  `purpose=b06-fixture-request-key-v1`. Memory only.
- Request fields, exactly: `purpose=b06-fixture-request-v1 instance_id audience nonce identity
  operation target auth`. `nonce` is `[A-Za-z0-9_-]{22,128}`, single use.
  `identity`: `symbol namespace data_source metadata_verified contract contract_id rollover_id
  session_id trading_date`. `operation` is `projection` (`target` null) or `currentness`
  (`target` = `event snapshot_id digest` of the publication being rechecked).
- Endpoint (modelled, no socket): POST, literal 127.0.0.1, configured port, `/b06/v1/projection`,
  exact Host and Origin, `application/json`.

## Response

Signed current envelope, exactly: `schema_version=2 purpose=current_contextual_projection
issuer=synthetic-assistant key_id instance_id publication_event_seq request_nonce audience
context_current=true reason=current readiness meta response payload states unavailable
unsupported_zones signature`.

Signed noncurrent envelope: the same header through `reason`, then `response signature`.
`reason`: `invalidated superseded expired blocked unavailable` (`warming_up` is reserved).

- `readiness`: `context_ready_analysis_pending` (revision 0 only) or `full_analysis_ready`.
  Neither is an entry or actionable flag.
- `meta`: the nine identity fields, `snapshot_id supersedes_id asOf analysisAt sequence revision
  issuedAt publishedAt providerObservedAt completedAt providerExpiresAt completedExpiresAt
  serverLeaseExpiresAt originalExpiresAt digest`.
- `payload`: `version=1 source=synthetic contract issuedAt expiresAt lines`.
  `expiresAt` equals `meta.originalExpiresAt` in every response.
- Line: `id category label price color width style`; `id` is `drawing:[0-9a-f]{24}`; at most 100.
- `digest`: hex SHA-256 of the canonical `{meta (without digest), payload, readiness, states,
  unavailable, unsupported_zones}`. Informational for consumers.
- `response`: `at expiresAt`; `expiresAt = min(at + 1000, originalExpiresAt)` (noncurrent:
  `at + 1000`). Times satisfy `publishedAt <= response.at <= now < response.expiresAt`.

## Original absolute lease

- `originalExpiresAt = min(serverLeaseExpiresAt, providerExpiresAt, completedExpiresAt)`; equality
  with now is expired. The server lease is at most 20 s and has a monotonic guard.
- Nothing renews or moves it: not a repeated request, recheck, revision or re-pair. A producer may
  be handed a publication's existing lease; it can only shorten what it would otherwise grant.
- Consumers persist `originalExpiresAt` only. `response.expiresAt` bounds one permit and the
  "fresh" label, is held in memory and is never persisted.

## Ordering, revision, events

- `publication_event_seq` increments on every commit and invalidation, never on a response.
  Consumers keep a watermark per `instance_id` and never move it backwards or turn an invalidated
  event current again.
- `superseded` answers a stale `currentness` target and carries the live event. It authorizes
  nothing and is not recorded as an invalidation.
- New cutoff: revision 0, `supersedes_id` null, later `asOf`, higher `sequence`, new provider
  receipt or completed candle. `analysisAt <= issuedAt <= publishedAt`.
- Revision: same cutoff, `revision` + 1, higher `sequence`, `supersedes_id` = applied parent. Keeps
  `issuedAt`, `providerObservedAt`, `completedAt` and all deadlines exactly. Has its own
  `publishedAt >= analysisAt`. A first-seen revision (unknown parent) is rejected.

## Partial context (D06)

Current revision 0 may carry only validated session pairs. Every absent category is listed in
`unavailable`; a pair category is both lines or neither, high not below low, `developing` lines
labelled and styled as such. In a context publication `support`, `resistance` and `liquidity` are
unavailable and `unsupported_zones` is empty. Reports and history never qualify.

## Consumer mutation rule

Explicit Inspect of the exact chart, then one owner Sync per attempt; disconnect ends the Inspect.
Before every create, update and removal: a `currentness` request with a new nonce returning the
same event and publication, then, with no intervening await, a check that the chart scope, drawing
set and target line are unchanged and the permit is unexpired. One more recheck precedes reporting
current. Any failure: no further chart call, existing lines stay, partial results need explicit
recovery. Clear is separate and ownership-verified. Cross-process invalidation between the last
recheck and the chart call cannot be excluded.

## Errors

Refusals are unsigned: `schema_version=2 purpose=projection_error error`, with `error` matching
`[A-Z_]{1,40}` (for example `AUTH_SESSION RATE_LIMIT REPLAY REQUEST_AUTH MALFORMED_REQUEST
ENDPOINT`). They authorize nothing and move no watermark. Consumer codes include
`UNKNOWN_SCHEMA_OR_PURPOSE MISSING_PUBLISHEDAT PAYLOAD_EXPIRY_NOT_ORIGINAL REVISION_RENEWS_LEASE
EVENT_SEQ_REGRESSION EVENT_SEQ_REUSED INVALIDATED_EVENT EXPIRED_RESPONSE EXPIRED_PUBLICATION
CHART_CHANGED_DURING_RECHECK LIFECYCLE_TIMEOUT LIFECYCLE_UNSETTLED PRODUCER_<REASON>
PRODUCER_ERROR_<CODE>`.

## Admission (synthetic values, not a deployment policy)

Unauthenticated and projection attempts: 16 per rolling second; 120 projections per session.
Authenticated currentness: 320 per rolling second. All nonces: 4096 per session. Session 300 s,
pairing 60 s, body 64 KiB.

## Not covered

Canonical drawing ID derivation is not verifiable by consumers (a renamed final pair is not
detected). No runtime adapter, listener, browser WebCrypto build, installed permission or live data.
