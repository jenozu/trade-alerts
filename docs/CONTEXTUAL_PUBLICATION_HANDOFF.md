# Contextual publication and dashboard integration seam (PR #38)

This follow-up adds a presentation-only envelope; no runtime, aggregation, SNR, shared contract/schema, recorder, or browser adapter changes.

## Exact integration point

In the final-prefix branch of `Orchestrator.consume` in `src/live_first_runtime.py`, immediately after canonical snapshot validation and `display=readiness(...)`, call the isolated adapter using the full completed prefix `part` (not truncated chart candles):

```python
from src.contextual_publication import publish_contextual_levels

# market_feed_at_s must come from the independently verified observation
# feed and be evaluated at s["as_of_utc"]; see freshness conditions below.
display["contextual_levels"] = publish_contextual_levels(
    s, part, market_feed=market_feed_at_s,
    sessions_config=self.sessions, approved_closures=self.approved,
)
```

Publish snapshot, candles and this sidecar atomically using the existing `publication.set(..., display=display)`. Do not add the sidecar to the recorded bundle or canonical snapshot. The existing dashboard runtime merge of display fields reads it. Synthetic fixture exports include it for browser verification. The adapter validates the canonical snapshot, exact completed prefix tail, MNQ/rollover identity, and canonical feed at the same cutoff before calculation; each paired level/drawing passes the shared validators and stable ID helper. No calculation is based on strategy readiness, no scenario fields are generated, and existing recorded snapshots remain byte-for-byte unchanged.

**Freshness responsibility:** The old orchestrator passes "disconnected" to the analysis engine during SNR warmup; its snapshot feed is a strategy gate, not the observation feed. Use actual provider observation health, never promote snapshot feed or substitute "fresh" because levels exist. Current source cutoff may differ from engine cutoff (especially live wall clock or catch-up); feed owner must preserve true receipt timestamps and recompute ages against the canonical publication cutoff, only retain fresh if provider connection, receipt deadline, completed age bound and integrity checks still hold. Adapter rejects inconsistent age/receipt or prefix. Do not manufacture receipt times or fresh values. Reuse API publication lease/provider deadline behavior; do not extend validity from stale publication or update only the sidecar. On invalid input omit the sidecar or block publication, never reuse an older sidecar as fresh. If no same-cutoff canonical snapshot exists, no sidecar is displayed. This branch does not implement publication during a blocked runtime path where no snapshot is available.

## Display behavior

- Independent sidecar is authoritative for the eight owned session-level IDs, including removal of unavailable levels; no union with old copies. Explicit selected structural records use existing IDs; no new significance-selection policy.
- Canonical drawing IDs remain stable across price updates, finalization and freshness changes. Browser validates identity, timestamps, tick grid, paired drawing/level fields and per-session completeness metadata; Python remains the canonical authority. The sidecar does not enter export. If absent, existing legacy presentation behavior remains.
- Dashboard displays all four rows, exact prices, completed/developing/unavailable/stale, and data coverage. Offscreen chart lines remain listed; stale lines are visually marked; previous sidecar during updating is stale context only. Session checkbox controls chart/legend; readiness panel remains visible.
- Strategy gate is independent: warming, non-ready gate, NO ANALYSIS, stale context or updating suppress scenarios, action overlays and export. Existing canonical strategy snapshot remains unchanged. No new SNR gate or strategy rules; UI uses supplied gate.
- Optional selected_ids are accepted only from the same canonical snapshot, per prior chart-level module; otherwise structural selection stays unavailable. No TopstepX integration.

## Verification
Run from repository root:
`python -m pytest -q tests/test_independent_chart_levels.py tests/test_contextual_publication.py tests/test_live_contracts.py`
`python -m dashboard.export_fixtures`
Then in dashboard: `npm install --no-audit --no-fund && npm run build && npx playwright install chromium && npm test`.
Synthetic fixtures use actual adapter output; 4h SNR warming, other readings available, 8 independent levels, missing windows, stale context, retained updating envelope and invalid identity. Hosted verification is requested; no live/provider or full repository test claims.
