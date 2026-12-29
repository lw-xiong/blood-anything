### improvement: draft Python list.extend calls

- `out.extend(other)` on a local list now drafts as a `for` loop pushing each element (cloning `str` elements) into `out`, after type-checking the argument list type matches.
- Covered by drafted and gated `combine` (integer lists) and `names` (string lists) functions.
