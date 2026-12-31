### fix: reject mixed unknown list/map results in JS, Ruby and Lua recorders
- Only coerce `list<unknown>`/`map<unknown>` results to a concrete return type when the concrete type is a list/map of the same container kind, so an empty object beside integer records is reported as `mixed return types` instead of generating a Blood test literal that crashes `write_tests`.
- Regression test records a JS function that returns `{}` for one argument and a number for others.
