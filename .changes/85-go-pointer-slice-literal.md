### improvement: draft Go pointer slice literals
- Translate `[]*T{...}` literals as JSON value lists, track pointer element kinds through range loops, and allow dereferencing loop candidates.

