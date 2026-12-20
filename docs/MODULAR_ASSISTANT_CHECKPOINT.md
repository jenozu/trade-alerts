# Modular Trading Assistant checkpoint

This checkpoint delivers an independently runnable, loopback-only Windows practice application covering M01–M07 with deterministic synthetic inputs. It is intentionally not a live trading release: provider connectivity, chart synchronization, notifications, credential loading, recording of actual provider data, and order operations remain disabled.

## Completion matrix

| Assignment module | Delivered independently | Notes | Traceability |
|---|---:|---|---|
| M01 SNR & Momentum | Yes | Six timeframes; original signed SNR formula; strict ±1.25 classification; change, slope, alignment; completed/availability labels | A05/B02/B03 |
| M02 Market Context | Yes | PDH/PDL, London, overnight, premarket, significant support/resistance sample levels | A03/B03 |
| M03 Premarket Analysis | Yes | HTF/LTF context, preferred/alternative informational scenarios, confirmation/invalidation, manual refresh | B01/B03 |
| M04 Chart Tools | Yes (synthetic) | Explicit sync, owned registry, explicit Clear, no foreign-drawing deletion, no live transport | B04/B05/B06/B07 |
| M05 Setup Monitor | Yes (synthetic) | WATCH state, progress, invalidation/expiry, no automatic orders | C04–C06 |
| M06 Journal & Replay | Yes (practice journal demo) | Actual/practice separation; unknown P&L remains unknown; causal replay boundary documented | D01/D02 |
| M07 Performance Analytics | Yes (practice analytics demo) | Sample size, known P&L, win rate; incomplete/missing values remain unknown | D03 |

The assignment's A/B/C/D identifiers remain the authoritative traceability vocabulary. Barchart, standalone historical backtesting, and Trading Coach are not activated.

## Windows launch

1. Install Python 3.11+ and open PowerShell in the repository folder.
2. Run `powershell -ExecutionPolicy Bypass -File .\scripts\modular-app\start.ps1`, or double-click `scripts\modular-app\start.bat`.
3. Open `http://127.0.0.1:8765` in a browser.
4. Stop with `Ctrl+C`. The server binds only to loopback.

No credentials, packages, database migrations, or provider setup are required for the synthetic demo.

## Focused verification

From the repository root:

```text
python -m unittest discover -s tests/modular_app -p "test_*.py" -v
python -m py_compile app_modular/server.py
python app_modular/server.py
# in another terminal: curl http://127.0.0.1:8765/api/health
```

The health response must report `loopback_only: true`, `orders_enabled: false`, and `provider_enabled: false`. A real Topstep chart and live data source are not claimed or required by this checkpoint.
