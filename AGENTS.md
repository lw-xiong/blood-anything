# AGENTS.md

Blood Anything is a CLI that moves code into Blood, verified against the original. Blood was made for AI agents, and this repository is built for agent workflows.

## Commands

- `python3 blood_anything.py doctor`
- `python3 blood_anything.py selftest`
- `python3 -m unittest discover -s tests -v`
- `python3 blood_anything.py gate examples/demo`
- `python3 blood_anything.py gate examples/jsdemo`
- `python3 blood_anything.py gate examples/godemo`
- `python3 blood_anything.py context examples/demo`

## Rules

- Read `blood/port_tests.blood` and replace every stub in `blood/port.blood`.
- Keep generated Blood function names and signatures.
- Run the gate after each change; exit code 0 means every recorded case matched.
- For a new language, write `.blood-anything/adapter` following `docs/adapters.md`.
- Code stays comment-free unless a comment explains a non-obvious why.
- Tests run with the standard library only.

## Layout

- `blood_anything.py`: CLI and all backends (Python, JavaScript, generic adapter).
- `docs/adapters.md`: adapter protocol for any language.
- `docs/agents.md`: agent loop.
- `examples/`: Python, JavaScript, and Go demos with real Blood ports.
- `tests/`: unit tests.
- `site/`: GitHub Pages landing page.
