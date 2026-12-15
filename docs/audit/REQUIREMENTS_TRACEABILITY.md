# Requirements traceability — preliminary Batch 1 slice
Not comprehensive denominator; no overall percentage.
| ID | Requirement / source | Evidence | Status |
|---|---|---|---|
|SNR-1|Master §4 signed close14 / Wilder ATR14|signed_snr.py:29–40,75–109|Static supported, external parity missing|
|SNR-2|Strict ±1.25, null unavailable|live_contracts.py:191–229; signed_snr.py:75–89|Static supported|
|SNR-3|Separate provisional and completed, six TF alignment|signed_snr.py:116–179|Static supported at indicator boundary|
|SNR-4|Actual production aggregation and matching TradingView reference|fixture generator explicitly not production parity|Unverified|
|CON-1|Exact MNQ, causal receipt, normalized candles|live_contracts.py:148–188|Partial static|
|CON-2|Stale/unfinished evidence cannot authorize entries|live_contracts.py:371–431; live_first_analysis.py:219–229,305–314|Partial static, deeper adversarial tests pending|
|CON-3|Directional stop, worst edge risk, 0–4 targets|live_contracts.py:294–317|Static supported at contract boundary|
|STR-1|HTF distinct from LTF, no SNR-only entry|live_first_analysis.py:330–338,525–531|Static supported at adapter boundary|
|STR-2|Liquidity/sweep/displacement/MSS/retest|live_setup_state.py:171–184|Partial; S-001, original flags pending|
|STR-3|Break/accept/retest/micro BOS|live_setup_state.py:185–197|Partial; S-001|
|STR-4|Entry only after completed confirmations|live_first_analysis.py:525–531|Partial; evidence semantics pending|
|STR-5|Structural invalidation|live_setup_state.py:141–152; adapter 463–479|Partial; S-002|
|STR-6|Structural targets and risk warning, no mandatory target count|trade_planner.py:439–504; adapter 516–550|Failed spec match F-002; no fixed distance targets observed|
|STR-7|Causal historical feature outputs|live_first_analysis.py:205–208,288–299,577–584|Partial; underlying features unverified|
|DATA-1|Recover missing completed bars|live_first_analysis.py:205–208,224–225,314–318|Failed at engine instance F-001|
|PROV-1|Versioned precise strategy provenance|live_first_analysis.py:260–261|Partial F-003|
|TEST-1|Independent execution on exact revision|audit workflow committed, results pending|Unverified|

Evidence update: SNR-1 independent synthetic oracle verified for two signs and four cutoffs each; external parity still missing. DATA-1 engine failure reproduced (not fixed). TEST-1 initial three probes executed at exact PR34 SHA; comprehensive verification pending. E-001/002/003 owner-reported, feed investigation pending.

## Second slice
DATA-1 failed at engine, store and orchestrator: F-001; restart/rollover observation not verified. DATA-2 exact contract selection/metadata: static supported (live_projectx.py:63–79), provider truth not independently verified. DATA-3 unclassified gaps and stale trade/close fail closed: static supported (408–439), recoverability failed. DATA-4 live provider event shapes: failed pinned parser F-005/F-006, owner fix not reviewed. SNR-4 UTC full contiguous buckets static supported in runtime; TradingView session parity unverified. STR-2 reversal core ordering static supported except same-bar ambiguity and identity S-001; STR-3 micro-BOS independently required by master but substituted by continuation sequence F-004. STR-7 local causal pivot and nominal data clock static supported; integrated suffix test pending. SEC-1 read-only REST allowlist and sanitized exceptions static supported in reviewed scope; full security batch pending. F-007 warmup gap policy fail-closed but no usable bounded rollover path in pinned manager; owner config in development. No overall requirements percentage.

Second CI evidence: SNR-1 two sign tests, SNR-4 five-minute OHLC and receipt cutoff independently executed; STR-2/3 component chain independently executed for both directions and failed/incomplete retest, not integrated state or actual strategy approval; STR-3 F-004 reproduced; STR-7 two component suffix probes passed; DATA-1 F-001 engine/store reproduced; DATA-4 F-005/F-006 reproduced. All pending complete pipeline acceptance. S-004 is raw helper exposure, not verified replay leak.

Third CI: F-002 independently reproduced, pivot right-side delay and HTF hierarchy arithmetic verified; four full-engine receipt-cutoff perturbation cases passed; no full-entry validation. S-004 raw helper exposure independently reproduced; integrated replay not verified. STR-5 partial, F-008 advertised invalidation wiring gap; STR-8 premarket preferred/alternative scenarios failed static comparison F-009; independent full premarket probe pending. DATA-5 latency risk pending synthetic performance and actual Windows measurement.

Further source: PROV-2 stable scenario/drawing identity fails static inspection on confluence triggers (F-010); STR-6 active structural target/entry zone lifecycle fails static inspection for last-non-null FVG (F-011); DATA-5 bounded latency risk F-012 source-level service ceiling. DATA-2/SEC-1 static read-only boundary and exact-contract rollover reviewed; no current provider parity or credential verification. DATA-3 fixed ET sessions and required explicit approved gaps inspected. No overall coverage percentage; positive unmocked entry and actual Windows latency remain unverified.

Contract remainder static reviewed: same-session/contract monotonically increasing sequence, revision lineage, publication-time visibility, stable drawing helper, fresh exact-contract export, Decimal tick-grid risk; full original schema/test parity and consumer enforcement not verified. TEST-1 verified 25 independent tests at exact PR34 head (third CI), not 45 owner-reported local tests or upcoming runs.

Fourth/focused run: DATA-1 manager and runtime failure reproduced, STR-5 F-008 helper reproduced, STR-8 premarket absence observed, PROV-2 F-010 stable identity failure reproduced, STR-6 F-011 stale boundary reproduced, DATA-5 F-012 one-event step and synthetic warmup timing measured. 36 distinct independent passing probes, no positive full-engine entry case. Original Pine reference, provider fixes/observations, strategy approvals still outstanding.

## Batch 3/4 preliminary
REC-1 immutable recording and receipt/publication visibility static supported; independent roundtrip/revision and rollback tests pending. REC-2 restart recovery partial, F-013 clean interruption missing; original actual live recording intentionally disabled pending provider permission (not a reason to bypass). FIN-1 MNQ Decimal FIFO, partial cost allocation and unknown net static supported; independent arithmetic tests pending. FIN-2 journal correction/CSV validation static partial F-014. FIN-3 MFE/MAE bounded single entry/exit only, scale-out and post-exit horizon requirement unfulfilled F-015. REP-1 cursor/event sequence and blind projection static supported; independent test pending. REP-2 uncertain execution fail-closed static supported but runtime-recorded data compatibility F-016. COACH-1 decision-time associations, retrospective plan and uncertainty distinctions static supported; S-005 pending. COACH-2 education/AI/privacy and longitudinal acceptance incomplete. No permission to persist provider data.

Batch3/4 11 independent passing probes: FIN-1 supported mirrored FIFO/fees, REC-1 causal revision, REC-2 F-013, FIN-2 F-014, FIN-3 F-015, REP-1 blind/hindsight, REP-2 F-016, COACH-1 F-017 local boundary. COACH-2 deterministic education and explicit adapter opt-in static supported; no external AI tested. B5 UI-1 six timeframe chart, no daily/user drawings F-020; UI-2 canonical drawing lifecycle F-018; UI-3 partial decoding F-019; UI-4 journal/private practice typed routes static supported. B6 SEC-1 local read-only boundary static supported; SEC-2 Topstep fixture-only existing tests verified, S-006 report sanitization pending; real platform not approved/tested. No percentage or overall pass claim.

Existing selected original strategy 228 and storage/replay 87 regression cases passed independently observed logs (not independently authored). SEC-2 S-006 boundary reproduced on synthetic report. Contract structural JSON-schema vs semantic Python checks and state machine event-binding probes added; not yet verified. Original state-machine tests explicitly hand-author legacy flags; their positive ENTRY VALID states cannot close true OHLC-to-wire acceptance.

UI-2/3 independently reproduced F-018/019, UI-1 F-020 static coverage gap remains. All current findings remain open. No production repairs.

CON/STR-4 S-001/003 helper/contract probes verified; original state tests 34 incl storage pass. DATA original runtime 31 pass; final-head development CI full suite 1100 passed, but browser CSV transition fails F-021. UI-4 remains PARTIALLY IMPLEMENTED, original exact final tree Windows build and focused 72 tests verified, personal Windows not verified. Merge ancestry fully checked PR22–32 and coach executable pin; latest coach documentation absent. Formal evidence-unit matrix and release gates in separate documents; denominator does not represent exhaustive atomic spec coverage.

Final boundary run 49438188737 job 152180499816: SEC-03 privacy concern promoted F-024; HIST-06/REP-02 shared API clients/alternate TF and exposure guards pass; SEC-01 actual Host/origin/size/unknown/no-store bounded scope. Final source-clause evidence index in FINAL_REQUIREMENTS_TRACEABILITY.md and grouped matrix unchanged denominator. No double-counting. External acceptance gates remain blocked; final handoff delivered.
