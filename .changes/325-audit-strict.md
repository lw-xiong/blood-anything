### feat: fail audit on warnings with --strict

- `audit --strict` exits 1 when warnings are present, and `audit --out PATH` writes findings JSON to PATH.
