### feat: prune stale known failures

- `diff --prune-known-failures PATH` keeps only known-failure entries that still fail now, rewriting the file and reporting `pruned_known`.
