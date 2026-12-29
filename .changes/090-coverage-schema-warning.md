### improvement: report state schema in coverage and warn when it is old

- `coverage --json` now carries the state `schema`, and human-readable coverage prints a warning telling users to run `transfuse --refresh` when the schema is not current.
- Covered by assertions on the payload schema and the stderr warning for a schema-1 state file.
