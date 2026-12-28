### fix: prevent bridge wrapper locals from colliding with parameter names

- Generated ctypes wrappers now prefix helper locals (`_ba_data`, `_ba_buffer`, `_ba_size`, `_ba_result`) and lengthen the prefix if a parameter already uses it.
- Covered string and integer parameter names such as `data0`, `size` and `result` that previously corrupted bridge arguments.
