### feat: draft Go multi-name var declarations and strconv.ParseInt base 10
- Parse multi-name `var a, b int` declarations (zero-value defaults or paired initializers) and emit one assignment per name; single-name behavior is unchanged.
- Draft `strconv.ParseInt(s, 10, 64)` (and bitSize `0`) through the existing `__go_atoi` `(i64, bool)` lowering; other bases or bit sizes stay unsupported.
