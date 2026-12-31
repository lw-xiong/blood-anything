### feat: draft Go CutLast/IndexAny/ContainsRune, multi-rune Trim cutsets, Replace(..., -1), parallel new locals and general for conditions
- Draft `strings.CutLast` (tuple `(str, str, bool)`), `strings.IndexAny` (byte-offset scan via `char_indices`), `strings.ContainsRune`, and `strings.Replace(s, old, new, -1)` as `str.replace`.
- Draft `strings.TrimRight`/`TrimLeft` with any cutset (not just one rune) through `__go_trim_cut_right`/`__go_trim_cut_left`, using `char_indices` byte offsets and UTF-8 width from the codepoint.
- Parallel tuple assignment now infers and declares new scalar/string locals (`x, y := a, b`, `host, path := "", ""`) instead of requiring existing types.
- Draft C-style Go `for i := start; cond; i++/i--` loops with arbitrary boolean conditions as `while` loops with init and post statements (skipped when the body contains `continue`, where post semantics would differ).
