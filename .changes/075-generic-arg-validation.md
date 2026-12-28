### fix: validate adapter request arguments against declared types

- `record_generic` now skips `--inputs` cases whose arguments do not match the declared parameter types (with JSON arrays read as tuples), and skips non-serializable argument values, instead of forwarding mismatched calls that produced unusable records.
- Covered by a tuple adapter test that includes a good tuple case and a wrong-type case.
