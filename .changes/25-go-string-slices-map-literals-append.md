### feat: draft Go string slices, map literals and append
- Parse Go slice expressions (`s[:n]`, `s[n:]`, `s[a:b]`) in postfix position and translate string slicing to Blood `s[start..end].clone()` (list slicing stays unsupported).
- Parse `map[K]V{...}` literals into map assignments and rewrite `x = append(x, v)` statements to Blood `x.push(v)`.
