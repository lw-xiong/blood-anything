### improvement: draft Python list membership tests

- Python drafts translate `x in xs` and `x not in xs` for `list<T>` arguments into Blood `.contains(x)` calls (negated for `not in`), cloning string elements for `list<str>`.
- Element type mismatches and unsupported containers report a reason and stay manual stubs.
