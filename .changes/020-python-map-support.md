### feat: Python map support

- Python string-keyed homogeneous scalar dicts record, replay, fuzz and gate as Blood `Map<str, T>`.
- Generated tests build map arguments with `Map.new<str, T>()` plus `insert`, compare returned maps by length and `get` per key, and support empty dict results via annotations.
- `draft`, `bench` and `bridge` explicitly skip map signatures with clear reasons.
