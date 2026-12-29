### feat: draft Python str.join calls

- `sep.join(parts)` on a `list<str>` argument now drafts as `std.text.join(parts, sep)` returning `str`; keyword arguments and non-string-list arguments stay skipped.
- Covered by drafted and gated `joined` and `joined_default` functions.
