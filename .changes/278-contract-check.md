### feat: verify contract manifest with --check

- `contract --check PATH` compares the current digest against a saved manifest, adds `{expected, matches}` to JSON output, and exits 1 on mismatch.
