### improvement: draft Python min() and max() list returns

- A returned `min(xs)`/`max(xs)` for a `list<i64>`/`list<f64>` and matching scalar return type now drafts as `let best = xs[0u64]`, a loop comparing each item, and `best`; guards for empty lists remain in the surrounding code from recorded cases.
- Covered by drafted and gated guarded `biggest` and `smallest` functions.
