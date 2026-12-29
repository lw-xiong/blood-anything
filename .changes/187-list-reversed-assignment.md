### feat: draft Python list(reversed()) assignments

- `ys = list(reversed(xs))` and reassignment onto an existing local now draft as a cloned list followed by `.reverse()`, using a temporary when the target already exists; other call shapes stay skipped.
- Covered by drafted and gated `flip_into` and `flip_rewrite` functions.
