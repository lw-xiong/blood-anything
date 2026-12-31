### feat: draft Go strings.Map with simple rune callbacks
- Parse `strings.Map(func(r rune) rune { ... }, s)` callbacks in `GoParser`: `if cond { return val }` chains, tagless `switch { case conds: return val; default: return val }`, and a trailing `return val` fallback; result values must be the rune itself or a valid rune constant (negative values drop the rune).
- Lower to a per-rune scan over `.chars()` with `std.text.push_char`/`std.text.Char` into `std.bytes.Bytes`; conditions may reference captured constants (e.g. `strings.ContainsRune(const, r)`).
