# NQ/MNQ Market Analysis Engine — Methodology, Reverse Engineering & Implementation Specification
## Part 01 — Actual Execution Methodology
Research ID NQ-MAE-01; version 0.1, sanitized persistence edition. Research only. This document reconstructs the substantive original Section 1 response; it is not a verbatim transcript. Historical assertions are carried forward from that audit, not independently reverified here. Exact private account values, trade prices, original screenshots and transcripts are omitted; numerical illustrations below are synthetic unless explicitly identified as public instrument specifications.

## 1.0 Executive finding
The ordinary conversational process is not established as a pre-existing deterministic algorithm. It combines visual interpretation of multi-timeframe charts, market structure and price behavior, significant levels, reconciliation of conflicting timeframes, conditional scenarios, continuity, user preferences and arithmetic. Some components are directly reproducible, others require formal definitions, others may benefit from AI. The objective is to preserve demonstrated behavior, not invent a new indicator or claim predictive validity.

## 1.1 Evidence classification and boundaries
VERIFIED: directly supported by accessible evidence; OBSERVED: visible in source; USER-DEFINED: explicit instructions; INFERRED: reasonable reconstruction; PROPOSED: new formalization; UNVALIDATED: requires tests; UNKNOWN: unavailable. A document proves documentation, not execution; code proves authorship, not execution; a reported price proves reporting, not accurate measurement; proposed architecture is not historical architecture.
### 1.1.1 Sources
E01 original chat, E02 historical retrieval, E03 chart archive, E04 strategy text, E05 NotebookLM strategy reference, E06 history exports, E07 JSON template, E08 separate development discussions. See evidence register. Prior audit reported charts Aug–Dec 2026 and retrieved examples back to May 2025. Full line-by-line audit and screenshot matching not complete.
### 1.1.2 Source integrity
SRC-001: prior audit reported identical history files, SHA-256 2d8610908b58b97a289249f5beda6ceafc838a24508f88b38fd78826bd926233, approximately 774,000 decoded characters. Keyword counts Python 62, script 227, CSV 22, screenshot 19, CHoCH 202, probability 51, update 145, OHLCV 0. Counts locate evidence, not execution frequency; Python mentions include webhooks, replay, notifications and future tools. No independent recheck in this persistence phase.

## 1.2 Direct answers
| Question | Finding |
|---|---|
| Python routinely executed? | No execution reported in reviewed Dec 21 response; full historical record unknown. |
| Reused script? | No recurring dependency identified. |
| New code each time? | No evidence of routine code generation. |
| Mathematics? | Yes, particularly risk arithmetic and distances. |
| Visual interpretation? | Best-supported ordinary workflow. |
| External data? | Not evidenced in reviewed response; separate workflows exist. |
| Raw OHLCV? | Not established for ordinary screenshots. |
| Prior analyses? | Explicitly referenced in updates. |
| Deterministic rules? | Arithmetic and explicit conditions deterministic; structure qualitative. |
| Scoring/probability model? | No verified weights or calibration. |
| State database? | Not established. |
| Fresh interpretation? | Inferred, conditioned on context. |
Framework reused; interpretation regenerated, not established as saved program execution.

## 1.3 Functional execution architecture
EXEC-001 INFERRED: screenshots + prior context → visual observation (candles, price, range, indicators, pivots, volume) → HTF broader context / intraday location / LTF momentum → reconcile conflicting evidence and previous scenarios → primary and alternative conditions → risk and execution constraints → structured report → reassess on update. This is a functional reconstruction, not an internal trace or verified module ordering. No established intermediate database, feature vector, dedicated prediction model or analysis service.

## 1.4 Python execution audit
### 1.4.1 Ordinary analysis
EXEC-002: prior audit reported no Python execution in Dec 21 09:26 response, which included current price, six timeframe classifications, levels, recovery and bearish alternative, earlier short invalidation, account arithmetic and diagram. Full historical tool logs unavailable; absence of visible code alone cannot prove no tool execution.
### 1.4.2 Related work
2025 webhook listeners/alerts; May 2026 OHLCV retrieval and chart reconstruction proposals; Aug backtesting development; Sep ProjectX data collector and structured analysis architecture; Oct rollover diagnostics (reported run_isolated_rollover_check.py); Dec SNR/modular application. These are separate workflows. Proposed ProjectX → Python collector → normalization → aggregation → deterministic features → JSON → AI does not establish ordinary chat execution.
### 1.4.3 Reusable script
EXEC-003 UNKNOWN: no script name/location, source, daily inputs, execution logs, generated features/scenarios or output match established for ordinary chat. Do not instruct engineers to extract a nonexistent verified algorithm; reconstruct behavior and validate newly introduced rules.
### 1.4.4 New code
Ordinary sequence is screenshots → report → updated screenshots → revised report. No routine intermediate code, parsed datasets, logs, indicator calculations, config, execution timestamps or statistical output identified. Missing logs limit certainty.
### 1.4.5 Research tools
Prior audit reported Python/terminal file inspection and duplicate checksum; research tooling is not historical market analysis tooling.

## 1.5 Visual interpretation
### 1.5.1 Preprocessed chart
EXEC-004 OBSERVED: chart platform receives data, aggregates candles, calculates indicators, renders axes, pivots, volume and manual objects. Model can interpret visible results without reconstructing underlying calculations. Illustrative pattern: rising swings, pullback toward prior low, recovery toward resistance; visible trend and relative position, but exact OHLCV, indicator parameters, candle statistics and order flow unavailable.
### 1.5.2 Information classes
Direct observation (displayed price), visual estimate (approximate swing), interpretation (recovery developing), calculation (difference between two values). Decimal formatting does not establish exactness; proposed order prices and rounded levels are distinct.
### 1.5.3 Contextual relationships
Broader uptrend with smaller downtrend; impulse then overlapping consolidation; repeated resistance rejection; sharp selloff/recovery; LTF breakout near HTF resistance; reclaim of broken support. Algorithms require definitions of swing, impulse, overlap, rejection, recovery and significance not yet established.

## 1.6 Mathematical calculations
### 1.6.1 Risk arithmetic
CALC-001–004 VERIFIED arithmetic, historical example reported in prior audit; private original values excluded. Synthetic worked example: balance $50,000, MLL $49,500, daily loss limit $1,000, realized loss $550, 10 MNQ, stop 20 points. Cushion C=B−MLL=$500. Daily allowance D=limit−abs(loss)=$450 (only for negative realized P&L; provider accounting, unrealized P&L and fees must be verified). MNQ point value $2, NQ $20. Gross risk R=N×stop distance×point value=10×20×2=$400. Exposure fraction R/C×100=80%. Remaining cushion after full stop $100, excluding slippage/fees. Original example showed exposure near entire cushion; exact private amounts omitted.
### 1.6.2 Reproducible calculator
Inputs instrument, quantity, stop distance, balance, MLL. Output cushion, gross risk, percentage (undefined if cushion <=0), residual cushion. Example varying 1/2/3/5/10/20 contracts and 5–50 points demonstrates arithmetic, not a recommendation. No AI needed.
### 1.6.3 Price distances
CALC-005: long target distance=target−entry; short=entry−target; RR=abs(target−entry)/abs(entry−stop), undefined for zero stop distance. Valid arithmetic does not prove it was performed before selecting levels.
### 1.6.4 Unestablished calculations
ATR, rolling standard deviation, relative volume ratio, regression slope, quantitative trend strength, swing prominence, structure strength, breakout probability, conditional expectancy, ML prediction, Monte Carlo not established as routine. “Strong displacement” does not prove 1.5 ATR or two standard deviations. EXEC-005 INFERRED: interpretation less mathematical than risk arithmetic.

## 1.7 External data and OHLCV
### 1.7.1 Screenshot availability
DATA-001 VERIFIED: displayed last price, symbol, timeframe usually visible; historical candles visually available, exact historical OHLC generally unavailable; volume approximate unless labeled; indicator values where labeled, config generally absent; bid/ask only if displayed; historical bid/ask, depth and trade-by-trade absent unless supplied. No automatic broker/feed access.
### 1.7.2 External retrieval
Reviewed Dec 21 response had no reported ProjectX, TradingView, broker, Barchart, CSV, news or live verification call. Current price means screenshot price, not independently verified live quote. DATA-002: seven screenshots 4H/1H/30m/15m/5m/2m/1m captured 09:08:09–09:08:54, approximately 45 seconds apart; displayed prices differed. Exact prices omitted. Synchronized OHLCV would improve temporal consistency.
### 1.7.3 Related data workflows
DATA-003 OBSERVED: ProjectX, TradingView CSV, Barchart, candle reconstruction, indicator parity, backtesting, rollover discussed; prior audit reported approximately 10,000 bars and separate 6,554 one-minute candles. DATA-004 UNKNOWN: usage in individual chat analyses.
### 1.7.4 Indicators
DATA-005: a purple line can be observed above/below price, crossing, slope, rejection or overlap without knowing formula; do not assume VWAP/EMA. Orange labeled R2/R1/P/S1/S2/S3 can be read without recalculation. DATA-006 UNKNOWN: pivot convention across configurations. Exact historical values omitted.
### 1.7.5 Instrument consistency
DATA-007: NQ1! continuous versus MNQH27 specific contract; expiration, back adjustment, rollover, feeds and NQ/MNQ activity can differ. DATA-P01 PROPOSED explicit instrument, contract, source, timestamp.

## 1.8 Prior context
### 1.8.1 Functional context
Preferences (stop, targets, window), analytical structure-first style, terminology, session context, earlier scenarios/levels/mistakes, supplied account context. CTX-001: updates explicitly refer to earlier scenarios.
### 1.8.2 Dec 21 sequence
HIST-009: 09:08 seven timeframes, broader expansion and premarket pullback; 09:17 prior short scenario and marked level; 09:26 upward impulse and challenge of prior swing; earlier short described as weakened and invalidated as originally proposed. Exact trade levels and account records excluded. Original trigger and outcome not independently established.
### 1.8.3 Retention
CTX-002 INFERRED: broader direction retained unless contradicted; session extremes retained; support/resistance reassessed; primary strengthened/weakened/invalidated; alternative promoted; immediate momentum and current price refreshed; risk preferences retained. Exact retention completeness unknown.
### 1.8.4 No recovered state object
No evidence of persistent structured database. Illustrative synthetic JSON: {"higher_timeframe_bias":"bullish","intraday_bias":"bearish_pullback","primary_scenario_id":"S001","scenario_status":"invalidated","last_confirmed_swing_high":20000,"last_update":"example timestamp"}. Proposed only; Section 8 formalizes.
### 1.8.5 Adaptation versus learning
Contextual adaptation and preference retention consistent with observed behavior; algorithm modification, statistical optimization and model parameter training not established. CTX-003 INFERRED. Predictive improvement requires testing.

## 1.9 Deterministic versus qualitative
### 1.9.1 Four categories
A arithmetic: high reproducibility with same inputs. B observable features: dependent on extraction. C conditional rules: reproducible once semantics defined. D qualitative significance, recovery, scenario ranking and conflict reconciliation: unvalidated repeatability.
### 1.9.2 Threshold example
Synthetic “above 20,075 bullish continuation strengthens.” Selecting threshold from nearby swing is discretionary; evaluating P(t)>20,075 is deterministic. But traded price vs completed 1m/5m close, penetration, retest or multiple candles accepting remain unspecified. RULE-001 VERIFIED conditional levels; RULE-002 UNKNOWN exact semantics.
### 1.9.3 Selection versus evaluation
Swing resistance: choose swing vs compare price; support: choose zone vs hold/break; sweep: choose liquidity reference vs penetrate/reclaim; breakout: choose range vs acceptance; invalidation: choose disproof vs monitor; target: choose destination vs measure reach. Selection carries discretion.
### 1.9.4 Weights
RULE-003 UNKNOWN formal weighting. Example S=.35H+.25M+.20L+.20V is invented illustration, not historical rule. RULE-004 INFERRED contextual prioritization, not vote.
### 1.9.5 Timeframe conflict
Daily/4H/1H bullish, 15m/5m/1m bearish: 3−3=0 vote loses hierarchical information; broader bullish trend may contain bearish retracement. RULE-005 observed output pattern, not fixed reversal algorithm.

## 1.10 Strategy documents versus execution
### 1.10.1 Layers
Reference theory, demonstrated conversation, future implementation overlap but differ. Strategy text documents ~50-point moves, 20–25 stop, 1H/30m context, 5m/2–3m/1m execution, PMH/PML/PDH/PDL/opening range/weekly extremes/pivots, sweep→CHoCH→retest, break→pullback→hold, EMA/Ichimoku, relative volume, BE ~1R or second favorable BOS, no-trade midrange/insufficient room/unconfirmed countertrend/news. Dec 21 report did not explicitly calculate EMA stacking, cloud, relative volume, weekly extremes, confluence score, opening range or verified FVG. DOC-001 documented concepts exceed demonstrated use; DOC-002 frequency unknown.
### 1.10.2 Risk templates
DOC-003: earlier 100 target/50 stop/BE at half target versus 20–25 stop/~50 target. Chronology and strategy identity unresolved; do not merge into universal rule.
### 1.10.3 JSON
DOC-004 structured output fields date, symbol, daily_bias, more_likely_scenario(direction, entry_zone, stop_loss, tp1–tp4, confirmation_criteria). Dec 17 2025 JSON reformatted as Markdown. DOC-005 separate executable engine unknown.

## 1.11 Historical inventory
HIST-001 May 8 2025 screenshot bias/liquidity/setups; HIST-002 May 14 bullish and exact-looking levels; HIST-003 May 15 regular/Heiken Ashi/updates; HIST-004 Dec 17 JSON; HIST-005 Mar 13 2026 visible charts; HIST-006 May 15 OHLCV reconstruction proposal; HIST-007 Sep 2 ProjectX/Python/AI proposal; HIST-008 Nov 26 retrospective; HIST-009 Dec 21 sequence. See evidence register; not case-study verdicts.
### 1.11.1 Precision
HIST-F01: prior audit noted off-tick historical price ending .32. NQ tick .25; indicator/theoretical values may be off tick, executable order must normalize. Original role unknown.
### 1.11.2 Candle representation
HIST-F02: May 15 regular 09:07, Heiken Ashi 09:13, 1/2/5m update 09:28. Transformed candles differ from traded OHLC; original pairs needed.
### 1.11.3 Chart-based analysis
Mar 13 report explicitly based on visible 4H/30m/15m/5m/2m/1m; sweeps, MSS, BOS, FVG. No fixed definitions established.
### 1.11.4 Prior acknowledgment
HIST-F03 Nov 26 described 4H/1H context, 15m session, 5m internal ranges, 1m/5m confirmation, sweeps/breaks, structural stops and targets; acknowledged nonmathematical definitions.

## 1.12 Ordinary cycle reconstruction
A establish instrument, timestamp, market phase, new/earlier charts, update instruction, prior plan. B observe current price, recent local low, recovery toward swing, consolidation, indicator, manual line, broader 5m uptrend/pullback, account fields if supplied. C classify HTF bullish, bearish premarket pullback recovering, 1m bullish, 5m transition unconfirmed. D select zones: overnight high, upper liquidity, resistance, critical breakout, potential support flip, internal support, major support, recent swing low; derivation may be visual, rounded, inherited or indicator influenced. E conditional primary: defend support and break swing resistance toward overnight high; alternative: reject resistance and break support toward lower internal levels. Synthetic illustration only: defend 20,040–45, break 20,070–75, target 20,140–45; alternative reject 20,070–75 and break 20,040 toward 20,020/20,000. Not historical prices or trade advice. F separate market direction from execution suitability; gross risk versus remaining cushion. G report current status, multi-timeframe structure, levels, scenarios, risk, conditional interpretation. Functional reconstruction, not private reasoning or proof of exact derivation.

## 1.13 Consistency
### 1.13.1 Recurring components
Multi-timeframe context, LTF momentum, key levels, primary/alternative, confirmation/invalidation, preferences, updates recur in reviewed examples; qualitative consistency ratings not measured frequencies. Exact definitions unknown.
### 1.13.2 Regenerated components
Current price, swings, momentum, range, support/resistance, scenarios, invalidation, targets, execution suitability depend on snapshot.
### 1.13.3 Not guaranteed
Identical images in fresh chats may produce different swing importance, zone boundaries, neutral/bullish classification, scenario order, indicator emphasis, prices, caution. REP-001 unvalidated exact repeatability; REP-002 inferred contextual contribution.
### 1.13.4 Reproducibility layers
Identical input possible; arithmetic established; feature, classification, scenario, execution and performance agreement unvalidated. Broad agreement can coexist with different entry prices; define tolerances later.

## 1.14 Weaknesses
| ID | Weakness and consequence | Follow-up |
|---|---|---|
| W01 | False precision: nearby rounded thresholds may not have tick-level evidence; significant for execution. | 2 provenance |
| W02 | Clean break, rejection, defense, acceptance, displacement, reversal lack exact semantics. | 4,6,7 |
| W03 | Earlier levels can anchor updates; one invalidation does not prove avoidance. | 8 independent reassessment |
| W04 | Dec 21 six timeframe classifications despite only two fresh charts; inherited HTF can become stale. | 8 data age |
| W05 | Unverified indicator identity/configuration. | 2 |
| W06 | More/less likely not calibrated or statistically supported. | 6,10 |
| W07 | Flexible two-sided scenarios can appear correct regardless of direction; record primary, first trigger, conditions. | 9,10 |
| W08 | User requested ignore manual lines; reported support zone near prior drawn short level. Independent candle justification possible, influence unknown. | 2 controlled chart comparison |
| W09 | Earlier short called invalidated, but original trigger missing; valid failed trade, untriggered setup, premature entry, preconfirmation change or invalidation cannot be distinguished. Account loss does not establish cause. | 9 |
| W10 | No complete audit trail: price source, candle, rule, supporting/conflicting observations, missing inputs and unconfirmed conditions. | 2–14 |

## 1.15 Implementation implications (not authorization)
Instrument/time/price extraction deterministic with raw data; session extremes deterministic once boundaries defined; arithmetic deterministic; indicators deterministic with known settings; swing/zone/momentum require formalization; multi-timeframe reconciliation and scenarios hybrid candidates; monitoring deterministic once semantics defined; structured state candidate; report AI or template. ARCH-P01 separate facts and interpretation; P02 numerical provenance; P03 state distinct from report; P04 validate formalization against history. Architecture selection deferred until rules and cases.

## 1.16 Findings register
See FINDINGS-REGISTER.md for all stable IDs SRC, EXEC, CALC, DATA, CTX, RULE, DOC, HIST-F, REP, ARCH. No silent reclassification. Persistence edition does not independently authenticate historical claims; future corrections append evidence and implications.

## 1.17 User requirements
See USER-REQUIREMENTS.md USR-001–014. Preserve context, separate structure/momentum, CHoCH not automatic reversal, conditional plans, no unsupported probabilities, incremental updates, liquidity versus reversal, manual-object exclusion when requested, risk preferences, no invented rules, research only, sequential execution and persistence.

## 1.18 Open questions
See OPEN-QUESTIONS.md Q01–Q16: older tools, price derivation, indicator settings, swings, confirmation, liquidity, ranking, stops, state, outcomes, accuracy, evolution, formalization, AI, reconstruction and recovery.

## 1.19 Completion assessment
All Section 1 questions addressed or explicitly limited: Python/reuse/new code, arithmetic, visual interpretation, external data/OHLCV, context, deterministic versus qualitative, consistency, evidence versus proposals, contradictions, evidence inventory, questions and implications. Research complete with evidence limitations, not validated performance or algorithm. No software tests/backtest performed.

## 1.20 Progress
1/15 complete (6.7%); 2–15 pending. See master checklist.

## 1.21 Handoff
Original checkpoint 351de9320489a32acd796148a67f61ec54695236; research branch only. Original local Git DNS failure, connector fallback; master checklist search and README lookup failed. Governance reconciliation before implementation. See handoffs for continuation. Private exact account values, financial exposure, trade prices, original screenshots/transcripts, sensitive identifiers and original interactive UI omitted; formulas and structural examples retained in static Markdown. No new private backup created; existing project attachments/chat are sources, not guaranteed future access.

## 1.22 Conclusions
No verified hidden recurring Python algorithm; partially deterministic arithmetic and conditions, qualitative structure/selection/ranking; accumulated context matters; raw OHLCV improves precision but does not reproduce interpretation by itself; apparent accuracy not demonstrated statistically. Preserve useful behavior, audit decisions, independently test measurable advantage. Stop before Section 2 until explicitly authorized.
