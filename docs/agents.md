# Using Blood Anything with AI agents

Blood was designed for AI agents. Blood Anything keeps that spirit: the tool does the deterministic work (record, generate, gate), and an agent does the writing and fixing.

## Agent loop

1. `blood-anything bleed <project> -- <workload>` or `blood-anything transfuse <project>`
2. Read `blood-anything context <project>` for a JSON list of units, signatures, and stubs remaining.
3. Read `blood/port_tests.blood` for recorded cases.
4. Replace each stub in `blood/port.blood` with Blood code.
5. `blood-anything gate <project>`. If it fails, read the failing case and repeat from step 4.
6. `blood-anything status <project>` to confirm every unit is ported.

The generated `blood/AGENTS.md` carries the same loop inside every project.

## Agent-readable output

- `blood-anything context <project>` prints machine-readable JSON: mode, units, Blood signatures, case counts, skipped counts, ported status, and `stubs_remaining`.
- `blood-anything doctor` prints the compiler version and available runtimes.
- `blood-anything gate <project>` exits 0 on pass and 1 on failure.
- Errors are plain text on stderr and never wait for input.

## Adding a language

1. Write `.blood-anything/adapter` (see [adapters.md](adapters.md)).
2. `blood-anything transfuse <project>` records the project.
3. Let the agent fill `blood/port.blood` and gate it.

The adapter is small and mechanical, which is exactly the part an agent is good at writing. No Blood Anything code changes are needed.

## Skill

The repository ships an agent skill at `skills/blood-anything/SKILL.md`.
