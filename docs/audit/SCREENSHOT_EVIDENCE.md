# Actual browser screenshot inspection
Run 49434601651, exact PR34 027108f2ab62acfc59a7cb6c97bf6b51968882ec. Actual artifact IDs 16830666371 workspace, 16830417060 practice, downloaded through GitHub and opened locally. Reviewed top 1100px viewport crops of all 12 actual PNGs (not every long-page section). No real provider data.
|Screenshot|Dimensions|Observed|
|---|---|---|
|01-live-trading|1440x62003|Transient NO ANALYSIS/calculating in visible viewport; capture spans huge page, not accepted stable chart|
|02-journal|1440x1100|Synthetic workspace, replay category, demo journal and creation form|
|03-trade-detail|1440x5993|Demo trade metrics, explicit recorded detail|
|03b-csv-preview|1440x3812|New synthetic trade detail, preview workflow reached per assertions|
|03c-csv-import|1440x3812|New trade detail still displayed prior reload; import result assertion passed; next reload required|
|04-session-review|1440x5944|Recorded session selection, timeline and candle/marker chart|
|04b-hindsight|1440x5339|Selected event cursor and chart; hindsight heading assertion passed|
|05-guided-replay|1440x3528|Guided-only warning, playback cursor and chart|
|10-blind-practice|1440x3699|Isolated mode, independent exposure, chart, no guidance|
|10b-assisted-practice|1440x5880|Assisted exposure and chart|
|11-practice-coaching|1440x7622|Review mode, post-practice workflow assertion passed|
|12-practice-restart|1440x5743|Persisted attempt history and review cursor after restart|
Normal workspace analytics/coach/settings/restart screenshots absent because equity assertion failed. Original CI failure not repaired. The very tall live screenshot and long tree displays motivate stable-state capture and usability review, not proof of layout failure. Source logs and artifact ZIPs synthetic only; do not upload private screenshots. No live Topstep screenshot claimed.
