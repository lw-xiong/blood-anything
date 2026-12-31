### feat: draft Go strconv.Atoi, multi-statement tail-if branches, list element writes and ContainsAny
- Draft `strconv.Atoi(s)` as a `__go_atoi` block expression returning a `(i64, bool)` tuple: full int64 range with overflow rejection, sign handling, and a `bool` ok flag. `err == nil` / `err != nil` comparisons on that flag lower to `true` comparisons in `Compare`.
- Extend `PyTranslator.branch()` to accept multi-statement branch bodies whose last entry is an expression, so tail `if` blocks with locals draft.
- Draft list element assignment `xs[i] = value` for scalar and `str` lists in `assign_text`.
- Draft `strings.ContainsAny(s, chars)` as a `__go_contains_any` codepoint scan.
