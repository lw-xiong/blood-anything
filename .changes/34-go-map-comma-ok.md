### feat: draft Go map comma-ok reads
- Wrap two-target subscript assignments `v, ok := m[k]` in a `__go_index2` synthetic returning `(value, bool)` via `if m.contains(k) { (m.get(k) ?? zero, true) } else { (zero, false) }`; works in plain assignment and `if v, ok := m[k]; ok` init form.
- Annotate the i64 zero literal as `0i64` in the tuple so Blood can infer the tuple element type without a binding annotation.
