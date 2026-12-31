### fix: kill descendant processes of a timed-out Python unit
- On the per-unit `SIGALRM` timeout, walk `/proc` descendants and `SIGKILL` them before skipping the unit, so a sampled function that spawns servers (e.g. `benchmark.run_perf_test:benchmark_run` starting `go run benchmark/mock_upstream.go`) leaves no orphaned listeners.
- Regression test times out a function that spawns a background `sleep` and asserts the child is gone.
