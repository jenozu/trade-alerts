# Barchart workflow timeout (not a Phase 2 gate)

Run 50861547606 (`Verify Barchart repairs`, dispatched by hand on `7b04d3e`) was
cancelled: the job exceeded its 15-minute limit while running the full suite. Its
focused downloader tests had passed. It reported no full-suite result.

It duplicated run 50861560832, which ran the full regression on the same commit
under a 30-minute limit and passed. No change was made to the Barchart workflow.
If it is to be used for full regression again, its limit needs raising, or its
full-suite step removed.
