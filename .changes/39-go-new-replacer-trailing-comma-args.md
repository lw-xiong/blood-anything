### feat: draft Go strings.NewReplacer and trailing commas in call arguments
- Track local `name := strings.NewReplacer(old, new, ...)` bindings in `GoParser` and rewrite `name.Replace(s)` (and inline `strings.NewReplacer(...).Replace(s)`) to a `__go_replacer` single-pass scanner: left-to-right, first matching pair in argument order, no overlapping matches, UTF-8 boundary checks with `std.bytes.Bytes` output. Empty `old` strings are rejected.
- Accept a trailing comma before `)` in `GoParser.args()`, fixing multi-line calls such as `strings.NewReplacer(\n "&amp;", "&",\n)`.
