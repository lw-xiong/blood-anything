### feat: draft Go strings.LastIndex, nested interpolations and local const
- Allow expressions containing quotes or braces inside Blood string interpolations (drop the quote/brace rejection in `string_chunks`), so `"[" + strings.TrimSuffix(s, "/") + "]"` and flag/status helpers draft.
- Draft `strings.LastIndex` and `strings.LastIndexByte` as a `__go_last_index` block expression scanning byte offsets with `is_char_boundary` guards (matches Go byte-offset results and avoids `utf8_boundary` traps on multibyte text).
- Draft local `const name = expr` declarations inside Go functions.
