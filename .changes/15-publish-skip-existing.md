### fix: make PyPI publish idempotent
- Pass `skip-existing: true` to the publish action so re-running a tag build after PyPI already holds that version exits green instead of failing with `400 File already exists`.
