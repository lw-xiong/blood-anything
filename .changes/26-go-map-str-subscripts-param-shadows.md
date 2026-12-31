### feat: draft Go map/str subscripts and string parameter shadows
- Shadow reassigned `str`, list and map parameters with a cloned local (`let s = s.clone()`) instead of rejecting them, so helpers that rewrite their string argument draft.
- Translate string indexing `s[i]` to `s.byte(i).to_i64()` and `map[K]V` subscript reads to `m.get(k) ?? zero` with Go zero-value defaults.
- Fold string `const` names into Blood interpolations, and reject `[]T(...)`/`map[K]V(...)` type conversions cleanly instead of consuming the rest of the function body.
