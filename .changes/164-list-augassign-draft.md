### improvement: draft Python list += literal assignments

- `out += [x, "!"]` on a local list now drafts as one `push` per literal element (cloning non-constant string elements), inside branches and loops.
- Covered by drafted and gated `positives` and `words` functions.
