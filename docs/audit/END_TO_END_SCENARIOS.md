# Required end-to-end scenario register (§23)
All inputs synthetic or mocked. Full-path acceptance is NOT established merely by helper or fixture tests. Evidence references TEST_EVIDENCE. Status PASS(scope) does not mean complete application acceptance; BLOCKED means missing positive end-to-end proof or known defect.
|#|Initial input / expected|Observed/evidence|Result and limitation|
|---|---|---|---|
|1|Bullish continuation OHLC, all stages then entry|9 cutoffs, all WAIT/no scenario; F-004/010; component sequence tested|BLOCKED; fixture not golden|
|2|Bearish continuation equivalent|9 cutoffs WAIT/no scenario|BLOCKED; same|
|3|Bull/bear reversal OHLC sweep/MSS/hold|18 cutoffs WAIT; two preferred WAIT in bearish case|BLOCKED; no golden positive|
|4|Failed reversal/retest before entry|Mirrored component failed-retest probes pass; F-008|PARTIAL; no full unmocked failure path|
|5|Sweep without sufficient confirmation|Component incomplete flag checks; no full-entry positive|PARTIAL; end-to-end isolated sweep not demonstrated|
|6|HTF bullish/LTF bearish retracement|Independent HTF arithmetic and fixture disagreement; no causal full-pipeline labeling proof|PARTIAL|
|7|Candidate structural invalidation|Helper F-008 discrepancy; browser F-018 stale overlay|BLOCKED|
|8|Stale quote/bar or disconnected input|Original runtime disconnect, lease/stale no bundle, original fixtures|PASS synthetic/mock runtime, real stream unknown|
|9|Missing B between A/C|Engine degraded, later repair rejected F-001|BLOCKED recovery; fail-closed initial behavior|
|10|Mock provider interruption and recovery|Original unchanged-prefix reconnect/new epoch passes; changed prefix blocked|PARTIAL F-001|
|11|Wrong/mixed/rolled contract|Original mixed identity rejection and session rollover tests; actual new contract sparse warmup unknown|PARTIAL F-007|
|12|Mirrored multi-entry/fill partials|Independent $44 gross/$37 net, original API journal|PASS local synthetic ledger|
|13|Partial exits, missing costs|Independent unknown net; existing partial equity checks|PASS supported metrics; F-015 excursions|
|14|Historical observation/reconstruction|Independent revision and prefix/suffix cutoff; recorded vs reconstructed tests|PARTIAL runtime recording/practice incompatibility|
|15|Independent blind attempt known fixture|Independent analysis hidden and original API guard|PASS synthetic application boundary; no proof unseen elsewhere|
|16|Reveal and guided attempt|Original irreversible assisted classification and repeated attempts|PASS API; expanded actual browser pending|
|17|Both stop/target touched within one candle|Original ambiguity test leaves fills unchanged, labeled stop-first assumption only|PASS synthetic model; actual intrabar unknown|
|18|Future candle/revision/note/endpoint attempt|Prefix/suffix and revision probes; original cutoff and alternate endpoint tests; S-004 raw helper field|PARTIAL no universal noninterference claim|
|19|Report win/loss/fees/period|Original arithmetic and report API assertions; independent FIFO|PARTIAL independent aggregate arithmetic pending|
|20|Coach evidence and unsupported claims|Original outcome vs discipline, cutoff and constrained adapter tests pass; F-017|PARTIAL|
|21|Stop/restart, old revisions|Crash recovery original; clean restart F-013; actual expanded browser pending|PARTIAL|
|22|Synthetic drawing create/update/revision|Topstep existing tests+mock browser pass at exact head|PASS synthetic only|
|23|Clear/update assistant lines while manual line exists|Topstep mock ownership and manual survival assertions pass|PASS synthetic only; real chart unverified|
|24|Malformed API fields, cross-origin, wrong attempt/category|Original local API rejects; F-019 frontend timestamp acceptance|PARTIAL no full security penetration|
|25|Optional service failure while runtime active|Source guard and original deterministic adapter failure; no independent concurrent optional-service test yet|PARTIAL|

Update after run 49434601651: #14 actual synthetic Session Review/hindsight + guided replay verified through browser, recorder-to-practice remains blocked F-016; #15/16 actual isolated practice browser/restart passes; #20 actual practice coach and saved review passes, ordinary workspace coach not reached; #21 isolated practice restart passed but normal restart still pending; #19 report heading rendered, net equity assertion failure under unknown cost investigation. #25 independent recorder fault probe committed, pending.

Further independent 49435409678 #19 aggregate mixed trade report arithmetic verified, unknown equity fixture verified. #25 injected recorder publish OSError during actual synthetic engine; valid publications before/after sticky failure, no second recorder attempt. PASS for synthetic fault path; workspace-init failure, concurrent workload and real provider not tested.

49435409457 both actual browser jobs pass, including #12/13 CSV workflow, #14 session review/guided/hindsight, #15/16 isolated blind/assisted practice, #19 exact gross/unknown net API+UI report, #20 ordinary/isolated coach and saved review, #21 both normal journal/preferences and practice restart. This upgrades those bounded synthetic workflows, not full 25 end-to-end acceptance, real provider or missing clean interruption marker. No positive true candle-to-wire entry confirmed.

Final 49438188737: #12/13 CSV privacy sentinel persistence F-024 (functional ledger still verified); #15/16/18 two-client isolated API and alternate TF/forward seek/old attempt/hindsight guards pass, not universal noninterference; #24 hostile Host/Origin, unknown fields, oversized command and no-store verified. No positive candle-to-wire path demonstrated, no live or platform access. This register is the final audit baseline disposition; W09 retests every case on remediation candidate with independent expected outputs.
