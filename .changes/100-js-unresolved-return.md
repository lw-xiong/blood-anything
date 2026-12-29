### fix: skip JavaScript functions whose only results are empty collections

- A JavaScript function returning only `[]` or `{}` recorded with return type `list<unknown>`/`map<unknown>`, which produced invalid Blood stubs; such units are now skipped with reason `unresolved return type`.
- Covered by list, object and list-builder-only functions asserting the skip reason and empty infos.
