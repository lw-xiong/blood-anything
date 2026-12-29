### improvement: bridge C ABI string-list returns

- `bridge` now exports functions returning `list<str>`: the wrapped call fills caller-supplied UTF-8 and length buffers and returns the count, or the negated combined requirement so the wrapper retries with larger buffers.
- The Python ctypes wrapper splits the result buffers back into strings. Covered by a bridged `shout_all(parts: list[str]) -> list[str]` with empty, padded and 300-byte inputs.
