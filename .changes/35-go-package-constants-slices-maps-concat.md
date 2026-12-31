### feat: draft Go package-level slice/map/constant-expression lookups
- Replace the line-oriented scalar constant scan with a token-based evaluator (`go_decl_candidates` + `GoConstEval`): supports escaped and raw strings, int/float/bool literals, unary signs, `+` string/number concatenation, `[]T{...}` and `[...]T{...}` list literals, and `map[string]T{...}` literals across multi-line declarations and grouped `var (...)`/`const (...)` blocks.
- Resolve package-level constant references across all files of a module in iterative passes (forward references such as `const flag = base + "Flag"` resolve once `base` is known).
- Render map constants as inline `Map.new` block expressions (with cloned string values) and list constants as array literals in `PyTranslator` name lookups.
