### feat: draft Go fixed-size array vars, byte-pair ranges and bitwise compound assignments
- Translate `var xs [N]T` declarations into zero-initialized Blood vectors and map `[N]T` in Go type conversion.
- Handle `for i, b := range bytes` pairs by indexing the byte vector and exposing byte values as `i64`.
- Parse and emit compound bitwise assignments (`&=`, `|=`, `^=`, `<<=`, `>>=`) for integer locals.
- Verified with the new Go gate test covering fixed arrays, byte range loops and bitwise assignment.
