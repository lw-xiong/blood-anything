### fix: reconcile mixed integer and float results in Python and generic recorders

- A Python function such as `def sum_floats(xs: list[float]) -> float: return sum(xs)` records `0` (an int) for the empty list and floats otherwise, so it was skipped as `mixed return types`; the Python worker recorder now promotes all numeric results to `f64` when any float appears, matching the JavaScript recorder and the generic adapter recorder.
- Covered by recording `sum_floats` and asserting `return_type == "f64"` and the empty-list result is `0.0`.
