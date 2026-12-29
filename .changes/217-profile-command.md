### feat: add profile command for workload hot spots

- `blood-anything profile <project> [--limit N] [--json] -- <python workload>` runs the workload under cProfile and lists the hottest matching project functions with `time_ms` and percentage share; `profile_hot` now shares `profile_hot_candidates` with the new command.
