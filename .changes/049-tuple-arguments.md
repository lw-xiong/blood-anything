### improvement: record tuple arguments for Python functions

- Python functions with scalar tuple parameters (`tuple[int, str]`, `tuple[int, int]`, and similar) now record and gate as Blood tuple arguments; samples, held-out inputs, generated replay tests and benchmark setup all render tuple literals.
- Unannotated collection inference keeps tuple argument types from recorded state during held-out checks, and the "tuple arguments are not supported" skip is gone.
