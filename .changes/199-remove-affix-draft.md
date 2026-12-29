### feat: draft Python removeprefix and removesuffix calls

- `text.removeprefix(prefix)` and `text.removesuffix(suffix)` now draft as a `starts_with`/`ends_with` guard around `std.text.strip_prefix`/`strip_suffix` with `?? text.clone()` fallback and a cloned else branch, preserving Python's unchanged-string result on a miss.
- Covered by drafted and gated `drop_prefix` and `drop_suffix` functions.
