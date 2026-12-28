# Blood port

This package is a Blood port prepared by blood-anything.

1. Read `port_tests.blood` for recorded cases. It is regenerated from state on every gate.
2. Replace each stub in `port.blood` with Blood code. Keep generated function names and signatures.
3. Run `blood-anything gate .` from the project root until it passes.

Add more cases with `blood-anything transfuse . --inputs cases.json --refresh` when a boundary is missing.
