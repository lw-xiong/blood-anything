### feat: add contract command for cross-machine SHA-256 digest

- `blood-anything contract <project> [--json]` computes SHA-256 hashes of state, port, tests, recorded source files and adapter, then emits a canonical manifest digest plus per-file hashes for verifying a migration boundary across machines.
