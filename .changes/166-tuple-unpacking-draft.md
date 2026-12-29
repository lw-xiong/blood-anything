### improvement: draft Python tuple unpacking from tuple values

- `a, b = pair` where `pair` is a scalar tuple parameter now drafts by binding a temporary and assigning `tmp.0`, `tmp.1` into declared locals or assigning existing scalar names.
- Covered by drafted and gated `pair_sum(pair)` and `unpack_add(pair, extra)` functions.
