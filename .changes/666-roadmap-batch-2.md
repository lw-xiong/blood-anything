### feat: whole-app record/replay/lift, test capture, shadow rollout and side-effect stand-ins

- Add `app record`, `app replay` and `app lift` for CLI and HTTP apps with file fixtures, fallback tracking and standalone Blood app verification.
- Add `transfuse --from-tests` Python/Node capture, `--pin-clock`, `--seed`, `--env`, rich `{args, files}` inputs, two-run unstable-case quarantine and `.blood-anything/quarantine.json`.
- Add `rollout` controls (`--enable`/`--disable`/`--share`/`--check`), live `shadow-proxy` with divergence JSONL + fallback-rate stats, and `standin` local HTTP/SMTP effect servers with redaction.
- Add `--sandbox docker` worker flags for CLI app execution and secret redaction in CLI/HTTP recordings.
- Add examples/app-cli and examples/app-http and tests.
