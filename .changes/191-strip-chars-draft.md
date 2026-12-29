### feat: draft Python str.strip(chars)

- `text.strip("xy")` and `text.strip(cut)` now draft as `std.text.trim_matches(text, chars)`, matching Python's both-ends character-set strip for the recorded cases; no-arg `strip()`/`lstrip()`/`rstrip()` keep their existing `trim` mapping.
- Covered by drafted and gated `trimmed` and `trimmed_var` functions.
