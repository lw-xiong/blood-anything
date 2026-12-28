### feat: record Python class methods

- Python discovery now includes non-private class methods: `@staticmethod`, `@classmethod`, and instance methods on classes with a no-argument constructor. Each instance call runs on a fresh instance.
- Class method metadata flows through state, provenance, held-out recording, benchmark previews and static scan output; drafting skips class methods with an explicit reason.
- Unconstructible classes are reported as skipped with `constructor failed`.
