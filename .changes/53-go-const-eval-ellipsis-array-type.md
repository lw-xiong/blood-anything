### fix: resolve Go `[...]T{...}` constant arrays in package constant evaluation
- Accept the tokenizer's single `...` token inside array type brackets in `GoConstEval.atom`.
- Restores drafting of functions that iterate package-level fixed-array constants.
- Verified by `test_go_draft_package_params_slice_and_map_constants`.

