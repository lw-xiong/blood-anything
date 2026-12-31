### feat: draft Go make lengths, trim cutsets, list slices and nil returns
- Escape control characters in `blood_literal` as `\xHH`; `safe_str` accepts them and Go/JS string unescaping handles `\xHH`, `\uHHHH`, `\a\b\f\v` (unlocks `"key\x1f"` style separators).
- Draft `make([]T, n)` as a zero-filled `Vec.new<T>()` loop block and `strings.TrimRight`/`TrimLeft` with a single-character cutset as `strip_suffix`/`strip_prefix` loop blocks.
- Translate Go list slicing `xs[a:b]` to Blood `xs[a..b].to_vec()`, and `return nil` for slice/map return types to `Vec.new`/`Map.new`.
