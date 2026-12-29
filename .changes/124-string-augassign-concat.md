### fix: draft string += with concatenated or f-string right sides

- String augmented assignment translated its right side with `expr` and rejected any result containing quotes or braces, so `out += k + ";"` failed with `unsupported interpolated expression`; it now decomposes the right side through `string_chunks` like plain concatenation returns.
- Covered by a drafted and gated `bang(s)` function using `out += s + "!"`.
