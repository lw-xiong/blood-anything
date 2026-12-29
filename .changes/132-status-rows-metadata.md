### improvement: include backend, file and stale flag in status rows

- `status --json` rows now carry `backend`, `file` and a boolean `stale` alongside status, counts and return type, so agents can route work without loading `context`.
- Covered by assertions in the status JSON test.
