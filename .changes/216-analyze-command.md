### feat: add analyze migration plan command

- `blood-anything analyze <project> [--json]` ranks discovered units by status (unrecorded, stale, stub, missing, skipped, ported), reports readiness (`ready`/`blocked`/`done`), case/error counts and skipped reasons, and summarizes totals; it works with or without an existing state file and never executes project code.
