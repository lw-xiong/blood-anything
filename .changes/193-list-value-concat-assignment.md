### feat: draft Python list value concatenation assignments

- `out = a + b` for `list<T>` values now drafts a cloned `a` and a push loop over `b` (cloning strings), assigning directly for new locals and through a temporary for existing ones.
- Covered by drafted and gated `joined_new` and `joined_rewrite` functions.
