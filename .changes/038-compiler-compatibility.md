### feat: compiler compatibility, upgrade checks and structured diagnostics

- Every gate checks the installed Blood compiler version against the supported range and fails clearly when unsupported; state records compiler, backend and stdlib provenance and passing gates save `last_gate` plus a `last-good` snapshot.
- Added `upgrade`: compile checks, structured diagnostics mapped to units and generated functions, categorized failures, compatibility report file, bounded `--repair` loop that keeps repairs only after behavioral gate passes, and full restoration of previous files on failure.
- CI matrix now runs Blood 0.0.25 and 0.0.24; added scheduled/manual compatibility workflow; `doctor` reports the C compiler.
