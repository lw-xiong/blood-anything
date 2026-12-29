### feat: add worth-it speedup ceiling command

- `blood-anything worth-it <project> [--target 1.5] [--limit N] [--json] -- <python workload>` profiles the workload, computes the hottest unit's share and ceiling speedup (`workload_time / (workload_time - hot_time)`), lists top candidates and reports whether the target is met; `profile_workload` now shares the candidate list and total workload time with `profile`/`bleed`.
