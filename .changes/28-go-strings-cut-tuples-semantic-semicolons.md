### feat: draft Go strings.Cut tuples and multi-line case lists
- Follow Go semicolon-insertion rules when tokenizing: only insert `;` after literals, identifiers (not keywords), `return`/`break`/`continue`/`fallthrough`, `)`, `]`, `}` and `++`/`--`. Multi-line `case` lists, wrapped expressions and line-continuation layouts now parse.
- Draft `strings.Cut`, `strings.CutPrefix` and `strings.CutSuffix` as Blood tuple expressions (`__go_cut`, `__go_cutprefix`, `__go_cutsuffix`) returning `tuple<str, str, bool>`/`tuple<str, bool>`.
- Allow `str` components in tuple destructuring (cloning field access) and skip `_` blank targets.
- Map `strings.IndexByte(s, c)` for ASCII rune literals to `s.find(chr)`.
