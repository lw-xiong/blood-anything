### improvement: draft chained method calls on strings and collections

- `PyTranslator.call` now evaluates any attribute receiver expression instead of only a bare parameter name, so `text.strip().lower()` and `text.upper().replace("A", "B")` draft into nested Blood method calls.
- Covered by drafted and gated `clean` and `tag` functions.
