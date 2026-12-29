### feat: draft Python dict clear calls

- `m.clear()` on a local `map<str, T>` now drafts as `m.clear()`; the statement previously fell through as an unsupported call.
- Covered by a drafted and gated `clear_big` function clearing maps with more than one entry.
