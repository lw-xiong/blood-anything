### improvement: draft Python tuple argument indexing

- Python drafts translate constant-index access on scalar tuple parameters (`pair[0]`, `pair[1]`) into Blood tuple field access with string cloning, and reject non-constant indexes, out-of-range indexes and non-parameter bases.
- Drafted tuple-argument functions compile and pass the gate with recorded and held-out cases.
