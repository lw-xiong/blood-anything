### feat: record and gate Python tuple returns

- Python functions returning tuples of scalar values (`int`, `float`, `str`, `bool`) record as Blood tuple return types and gate by tuple equality.
- Tuple metadata flows through stubs, annotations, generic inference and generated replay tests; tuple arguments remain unsupported and are skipped.
