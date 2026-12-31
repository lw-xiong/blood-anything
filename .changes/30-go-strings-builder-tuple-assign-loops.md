### feat: draft Go strings.Builder and tuple assignments inside loops
- Share tuple-destructuring lowering between block and loop bodies (new `PyTranslator.tuple_assign_lines`), so `k, v, ok := strings.Cut(...)` inside `for`/`if` bodies drafts instead of failing with `unsupported loop statement`.
- Draft `var b strings.Builder` as a `std.bytes.Bytes` local: `WriteString`→`push_str`, `WriteByte`→`push_byte` (byte-exact for UTF-8 input), `WriteRune`→`std.text.push_char` + `push_str`, `String()`→`to_str() ?? ""`, `Len()`→`len().to_i64()`, `Grow` no-op, `Reset`→new buffer.
- Add the `builder` internal type mapping to `std.bytes.Bytes`, a `str.clone()` expression method, and string `push` statement handling for UTF-8-safe str mutation.
