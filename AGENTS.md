# AGENTS.md

Blood Anything is a CLI that moves code into Blood, verified against the original. Blood was made for AI agents, and this repository is built for agent workflows.

## Commands

- `python3 blood_anything.py doctor`
- `python3 blood_anything.py selftest`
- `python3 -m unittest discover -s tests -v`
- `python3 blood_anything.py scan examples/demo --json`
- `python3 blood_anything.py draft examples/demo`
- `python3 blood_anything.py gate examples/demo`
- `python3 blood_anything.py gate examples/jsdemo`
- `python3 blood_anything.py gate examples/godemo`
- `python3 blood_anything.py context examples/demo`
- `python3 blood_anything.py coverage examples/demo`
- `python3 blood_anything.py fuzz examples/demo --cases 16 --seed 1`
- `python3 blood_anything.py mutate examples/demo --limit 5`
- `python3 blood_anything.py bench examples/demo --unit app:clamp --runs 2`
- `python3 blood_anything.py draft examples/godemo`
- `python3 blood_anything.py bridge examples/demo --json`
- `python3 blood_anything.py contracts examples/demo --json`
- `python3 blood_anything.py mcp`
- `python3 -m pytest benchmarks` (needs `benchmarks/requirements.txt`; CodSpeed runs them in CI)

## Rules

- Read `blood/port_tests.blood` for recorded cases, but never edit it: gate regenerates it from state.
- Replace every stub in `blood/port.blood`. Keep generated function names, signatures, and `fails { PortError }` clauses.
- Run the gate after each change; exit code 0 means every recorded, exception, and held-out case matched.
- `gate --json` gives failing cases; for `reason: stale_recordings` run `transfuse <project> --refresh`.
- For a new language, write `.blood-anything/adapter` following `docs/adapters.md`.
- Never edit `CHANGELOG.md` in a change; add one `.changes/<pr-number>-<slug>.md` fragment (see `.changes/README.md`). Releases merge fragments via `python3 scripts/release.py <version> --push`.
- Code stays comment-free unless a comment explains a non-obvious why.
- Tests run with the standard library only.

## Layout

- `blood_anything.py`: thin CLI entry and compatibility facade re-exporting `blood_anything_lib`.
- `blood_anything_lib/`: package implementation split into `languages/`, `recorders/`, `gate/`, `commands/`, plus `config.py`, `compiler.py`, `state.py`, `scan.py`, `drafting.py`, `cli.py`.
- `scripts/build-standalone.py`: builds the single-file `.pyz` from the shim plus package.
- `docs/how-it-works.md`: record, port, gate details and limits.
- `docs/adapters.md`: adapter protocol for any language.
- `docs/agents.md`: agent loop and failure reasons.
- `.changes/`: changelog fragments; releases fold them with `scripts/release.py`.
- `examples/`: Python, JavaScript, and Go demos with real Blood ports.
- `tests/`: unit tests.
- `benchmarks/`: pytest-codspeed benchmarks and their `fixtures/` project.
- `site/`: GitHub Pages landing page.
