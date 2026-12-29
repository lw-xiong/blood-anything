### improvement: status JSON reports project and toolchain metadata

- `status --json` now includes `project`, `tool_version`, `backend_version` and the recorded `compiler` blocks alongside `schema`, `stale` and `units`.
- Covered by extended assertions in the status JSON test.
