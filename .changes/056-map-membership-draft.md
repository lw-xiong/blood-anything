### improvement: draft Python map membership tests

- Python drafts translate `key in m` and `key not in m` for `Map<str, T>` arguments into Blood `.contains(key)` calls (negated for `not in`).
- Non-string keys and other membership shapes report an unsupported reason and stay manual stubs.
