### feat: draft Go integer division, grouped local const, one-shot Replace, SplitAfter and slices.Index
- Lower Go `/` to `__go_div`: integer operands produce integer division (Blood i64 `/` truncates toward zero, matching Go for negative operands), mixed or float operands convert to f64 division.
- Coerce untyped integer constant returns in `f64` functions to float literals (`return -1` → `-1.0`), matching Go untyped-constant rules.
- Parse grouped local `const ( name = expr ... )` blocks inside functions.
- Draft `strings.Replace(s, old, new, 1)` via `__go_replace_one` (first occurrence only), `strings.SplitAfter` with a non-empty constant separator, `slices.Index` for scalar/str lists, and `strings.IndexByte` with variable byte arguments via a byte-exact scan.
