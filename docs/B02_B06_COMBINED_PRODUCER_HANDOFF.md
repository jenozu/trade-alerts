# B02 / MVP1 — disabled synthetic producer integration handoff

**Status:** synthetic producer adapter implemented; targeted exact-checkpoint evidence below. **Draft PR59.** No merge, actual transport, installed permissions, provider access, chart calls, live activation, orders or new strategy.

## Ownership and immutable ancestry

| Role | Exact pin |
| --- | --- |
| Integration base, Trade Alerts PR58 | `c5d87b7bffb8d610151bed1fb06a027577942258` |
| Accepted B02 PR56 (ancestor of integration base) | `663ac523c49615f391dcf15cf71307d51e0a98a2` |
| Reused isolated B06-A producer prototype | `e8d8a266d093abe76b4a20da5f263b404dd74edb` |
| Trade Brain independent review PR13 | `6ecc6d69d98f88526cb245e3ec823a5e2fc6f72b` |
| Topstep accepted bounded consumer | `8d07e14c028c3175448785a69c6ccfcef96327b3` |
| B07 isolated QA | `cc52deb0c702b7ffa9d5fbc44592f30f88c0518c` |
| B03 isolated presentation PR51 | `66e70144e428b37f0bd4eb0ce1e810bc4a6bac4c` |

Nine standalone `preparation/b06_a` blobs were reused unchanged from the prototype, then `producer.py` gained only an explicit **MNQZ26 / SYNTH:MNQ:2026-12** exact-source fixture identity alternative to avoid relabelling the accepted runtime's contract ID. No generic alias mapping or real provider identity. The accepted B02 engine, app, live-feed, B03 dashboard and strategy files are untouched.

## Integration contract (schema version 2)

`preparation/b06_a/runtime_adapter.py` maps an immutable, validated canonical B02 snapshot and its matching independently verified contextual sidecar to the unchanged internal prototype projection. It requires synthetic mode, eligible `context_ready_analysis_pending` revision **zero** or `ready` full stage, exact snapshot/sidecar ID, instrument, cutoff, session and trading date; fresh observed feed, completed evidence and verified canonical horizontal-line IDs. Malformed, historical, stale, unavailable, unknown-scope and noncurrent sources fail closed.

The wire contract remains precisely `schema_version=2`, `purpose=current_contextual_projection`; P-256 SHA-256, fixed canonical ASCII sorted-key encoding, single-use nonce, audience/instance/key/identity binding, monotonic event sequence and original deadline constraints. **No added wire fields.** Same-snapshot repeated reads never emit a new producer publication or renew expiry. An explicit harness `attach()` is writer-serialized and forwards original runtime publication callbacks: block/withhold invalidates the signed projection synchronously in-process. The prototype's `currentness` request returns signed noncurrent for invalidated or superseded IDs. Client must independently recheck mutation boundaries; no cross-process atomicity assertion.

Canonical source `publication_issued_utc` and `publication_expires_utc` cap the original monotonic server lease. The bounded *synthetic-only* receipt/completed expiry is derived from already validated observation and max-completed-age; it is **not** a fabricated live provider deadline. Combined expiry is the minimum and equality is expired. No real source adaptation without separately verified authentic provider deadline. No source or clock extension, no reissue from replay. Current context revision zero can project independently validated session pairs, with unsupported support/resistance/liquidity explicitly unavailable; no inferred structure or discretionary trading signal. All B01/B03 reports and history are excluded from this signer.

## Golden vectors for B06 and B07

- `preparation/b06_a/contract_vectors.json`: original complete signed Python-to-Node v2 protocol pairing, HMAC authentication, currentness, supersession, invalidation and tamper cases. Git blob `e0d9df192a4bc4db7d1f52fdc1d3ab63226a1f45`.
- `preparation/b06_a/runtime_vectors.json`: **runtime-derived** validated canonical source, P-256 test-key signed positive current projection and recheck, signed negative superseded and invalidated responses, plus negative historical, stale, expired and incorrect-stage projection codes. Git blob `2c3c3caf8c5bb18277eefcaa29ede962b2ce8836`.
- `make_runtime_vectors.py` deterministically reproduces every field except intentionally randomized ECDSA signatures; `test_runtime_adapter.py` compares unsigned regenerated fields to tracked vectors and checks signatures with Node `verify_runtime_vectors.mjs`. The private scalar 1 and pairing secret in these synthetic fixtures are **public test-only** values and are NEVER valid production credentials.

## Targeted verification evidence and non-claims

- Hosted workflow [50353830162](https://github.com/jenozu/trade-alerts/actions/runs/50353830162), job `155337787082`, checked out **exact** `7d0aed1218970f0ac98d051246ed0594a9c33705`: original producer suite **26/26**, runtime adapter **7/7**, original and runtime Node golden signature/tamper verification PASS. No full B02 regression rerun. Earlier standalone 26/26 and adapter 5/5 also passed. Verified final successor below includes real accepted B02 Orchestrator fail-closed synthetic history and immediate block-callback regression.
- Hosted Python v3.11, Node v22; pinned actions; workflow `.github/workflows/verify-b02-b06-producer.yml` runs only targeted producer tests and golden checks on the isolated branch.
- Pre-existing PR56 fully accepted B02 evidence (1,345 full twice, 77 focused, 29 provenance, SNR, calendar and browser) reused from independent Trade Brain PR13. No redundant suite or real provider test.
- This adapter is **not** a live consumer wire/HTTP implementation. No real B06 extension/WebCrypto consumer run, installed permission, network listener or chart mutation was executed. B06/B07 must perform exact cross-repo adapter tests using these vectors and paired pins.

### Final targeted exact-code checkout: PASS

Hosted workflow **[50354187112](https://github.com/jenozu/trade-alerts/actions/runs/50354187112)**, job **155339040966** checked out precisely `dcfdb460d975d6892ae1708c89551f2db5083f17` on the isolated development branch. Actual job logs: **26/26** existing authenticated schema-v2 producer tests, **8/8** new adapter tests including accepted B02 Orchestrator fail-closed historical observation, immediate in-process unhealthy block invalidation, no GET renewal, expired/stale/history/cutoff/refusal, deterministic unsigned vector reproduction; **original Node protocol** and **runtime-derived Node P-256 signature/tamper golden verification** both passed. Exit success. This is exact checkout, not a synthetic PR merge ref. No broad B02 suite rerun. Earlier 50353946203 failed solely from missing `src` in the standalone unittest import context; corrected by targeted workflow `PYTHONPATH=.:src`; no safeguard or test weakened.

Handoff/documentation-only commits after this tested source checkpoint do not change the checked program/test/workflow tree. Producer source acceptance is **ACCEPT-WITH-LIMITS (disabled synthetic seam only)**; cross-repository Topstep consumer, B07 integrated scenario matrix, B03 HTTP/report panel, B08/B09 and production authorization remain separate gates.

## Isolation and B03 coordination

All changes under `preparation/b06_a/**` and the dedicated verification workflow; no `src/live_first_runtime.py`, `src/live_first_app.py`, `dashboard/**`, or report fixture edit. B03 remains owner of tracked lockfile, B01 report wiring and browser dashboard; integration coordination recorded on Trade Alerts PR58 comment **7848778539** and B03 PR51 comment **7848779269**. Coordinator alone reconciles successor branches, exact B03 stable pin and candidate manifests; PR59 must not merge unilaterally.

## Limitations and next eligible gates

1. Producer owner completed targeted exact-code verification at dcfdb460d975d6892ae1708c89551f2db5083f17 and verified the docs-only successor. Preserve accepted B02 evidence; obtain an independent review of producer adapter expiry semantics, exact identity and writer callback before coordinator integration acceptance.
2. Independent B06 consumer review of the signed producer vectors and first actual cross-repo adapter handshake. B06 owner exercises actual `p04/publication-envelope.js` and `createManualSync` port against both golden vector files, including mismatched nonce, identity, replay, expiry equality and invalidation; verify pairing/ephemeral-key provenance.
3. B07 binds the paired actual Python producer and JavaScript consumer at their explicit source pins, with independent negative oracle and all required variant traces. A portable cryptographic vector pass alone is **not** integrated B07 acceptance.
4. B03 owner independently wires frozen historical report; reports never authorize plotting. B08/B09 remain gated. Owner already approved conditional quiet-minute continuity, and optional full-analysis admission optimization remains deferred. No new owner approval, merge or activation implied.

Resume from PR59 exact head, compare against integration base and inspect targeted workflow logs before accepting synthetic handoff. Preserve original deadlines, authoritative identity, chart ownership, and metadata-only privacy gates.
