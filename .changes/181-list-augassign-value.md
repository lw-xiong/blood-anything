### feat: draft Python list += with list values

- `out += other` on local `list<T>` now drafts as a `for` loop pushing each item from `other` (cloning when `T` is `str`), matching `list.extend`; list-literal and non-list `+=` behavior is unchanged.
- Covered by drafted and gated `joinset` and `join_names` functions.
