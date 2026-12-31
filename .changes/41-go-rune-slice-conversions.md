### feat: draft Go []rune conversions and rune-slice to string
- Draft `[]rune(s)` as `__go_runes`: a `Vec<i64>` of codepoints from `.chars()`, so `len`, indexing, slicing and loops work on rune units (UTF-8 safe by construction, matching Go rune semantics).
- Draft `string(runesList)` as a `Vec<i64>` → `std.bytes.Bytes` conversion emitting U+FFFD for invalid rune values (Go's `utf8.EncodeRune` behaviour on out-of-range/surrogates), then `to_str()`.
- Let `string_chunks` delegate non-i64 `str(...)` conversions to full call translation, so `string(runes[:n]) + "…"` interpolation drafts.
