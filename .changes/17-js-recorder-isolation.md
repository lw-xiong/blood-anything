### fix: isolate JS recording per module
- Spawn one node recorder process per module instead of one for the whole project, so a file that calls `process.exit` or prints at import time is reported as skipped (`import failed: recorder exited with code N`) instead of killing the whole `transfuse` run before state is saved.
- A module that times out or emits unreadable output is likewise skipped.
- Regression test records a module that exits with code 2 on import alongside a normal module and asserts the normal unit still records.
