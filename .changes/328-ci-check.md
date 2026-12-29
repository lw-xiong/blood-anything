### feat: check CI workflow freshness with --check

- `ci --check` exits 1 when the generated workflow file is missing or differs from the current template, and 0 when it matches.
