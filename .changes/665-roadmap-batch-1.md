### feat: contracts inference, spec-first mode, sync/export, review artifacts and performance evidence

- Add `contracts --infer` / `--accept`, gate contract checks, hash-reviewed `gate --accept-known-failures`, `gate --base` and bounded arithmetic `prove`.
- Add spec-first `new` / `spec check` / `spec approve`, requiring red examples before approving and blocking unapproved specs in gate.
- Add `sync`, verified library `export`, and `jsonl-compare` protocol.
- Add `result` pagination, `pr-card`, `gate --junit`/`--sarif`, and `equiv` port/commit comparison.
- Add peak-RSS + startup/call reporting to `bench`, `bench-sweep` bridge overhead sweeps and `worth-it` token/time estimates.
- Add MCP HTTP/SSE transport, resources/prompts, Dockerfile, composite action, Windows smoke CI, pre-commit hook, standalone zipapp builder and editor docs.
- Add tests for all new commands.
