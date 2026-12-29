### feat: add report command for Markdown and JSON summaries

- `blood-anything report <project> [--json] [--out PATH]` combines state, analyze rows, coverage, skipped reasons and last gate into a Markdown report (status/readiness table) or JSON payload; `--out` writes it to disk for CI artifacts.
