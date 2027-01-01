### feat: fold anonymous Go struct constants and Go-style float-to-int overflow
- Parse anonymous struct constants and field accesses on constant structs.
- Match Go float-to-int overflow conversion semantics with signed-min fallback.

