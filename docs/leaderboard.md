# Benchmark leaderboard

Reproduce with `blood-anything gate <project>` and `blood-anything bench <project> --runs 3 --json` on the same machine and compiler. Include the exact command, backend, unit and workload args with every claim; timings include process startup.

| Project | Command | Notes |
| --- | --- | --- |
| examples/demo | `blood-anything bench examples/demo --runs 3 --json` | Python -> Blood; see JSON for measured `original_ms`, `blood_ms`, `speedup`, peak RSS and call/startup split |
| examples/jsdemo | `blood-anything bench examples/jsdemo --runs 3 --json` | JavaScript -> Blood |
| examples/godemo | `blood-anything bench examples/godemo --runs 3 --json` | Go fixture -> Blood |

Measured snapshot (examples/demo, runs=1, local Legion5): original 63.873 ms, Blood 1.525 ms, speedup 41.88x, original peak 22568 KB, Blood peak 12 KB; do not compare across machines without recording compiler version, CPU and seed.
