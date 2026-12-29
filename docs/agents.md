# Using Blood Anything with AI agents

Blood was designed for AI agents. Blood Anything keeps that spirit: the tool does the deterministic work (record, generate, gate, check freshness), and an agent does the writing and fixing.

## Agent loop

1. `blood-anything scan <project> --json` to see candidates without executing the project.
2. `blood-anything bleed <project> -- <workload>` or `blood-anything transfuse <project>`.
3. Read `blood-anything context <project>` for JSON: units, signatures, cases, errors, coverage, stale units, stubs remaining.
4. Replace each stub in `blood/port.blood` with Blood code.
5. `blood-anything gate <project> --json`.
6. If `reason` is `tests_failed`, read `tests.failures` and edit `blood/port.blood`, then repeat step 5.
7. If `reason` is `stale_recordings`, run `blood-anything transfuse <project> --refresh`, then fix any failing port and gate again.
8. `blood-anything status <project>` to confirm every unit is ported.

The generated `blood/AGENTS.md` carries the same loop inside every project. `blood/port_tests.blood` is regenerated on every gate, so do not edit it.

## Agent-readable output

- `blood-anything context <project>` prints JSON: schema, mode, adapter info, units (each with its backend, Blood signature, case and error counts, ported status and stale status), coverage counts, skipped units with reasons, `stubs_remaining`, and the recorded `compiler` provenance and `last_gate` summary.
- `blood-anything gate <project> --json` prints `{passed, reason, stale, unported, held_out_added, seed, tests:{exit_code, summary, failures}, units, cases}`. Exit code is 0 on pass and 1 on failure.
- `blood-anything scan <project> --json` prints static candidates (key, file, line, language, async) and whether an adapter is present.
- `blood-anything coverage <project> --json` prints discovered, recorded, skipped and per-file counts; `--fail-under N` sets an exit-code threshold.
- `blood-anything draft <project> --json` prints drafted and skipped units with reasons; `draft <project> --dry-run --json` previews without writing the port.
- `blood-anything mutate <project> --json` prints `{mutants, killed, survived, survivors, passed}`.
- `blood-anything bridge <project> --json` prints `{built, library, module, exported, skipped}`.
- `blood-anything contracts <project> --json` prints `{applied, skipped}` after applying `.blood-anything/contracts.json`.
- `blood-anything bench <project> --json` prints `{unit, backend, runs, original_ms, original_startup_ms, blood_ms, build_ms, speedup, note}`; `bench <project> --all --json` prints an array for every ported success-only unit.
- `blood-anything status <project>` lists each unit as ported, stale, stub, or missing; `--json` prints `{project, tool_version, backend_version, schema, compiler, stale, units}` with per-unit case and error counts.
- `blood-anything mcp` serves `doctor`, `scan`, `ir`, `upgrade`, `bench`, `context`, `gate`, `status`, `coverage`, `draft`, `mutate`, `bridge`, `contracts` and `fuzz` as MCP tools over stdio; `bridge` accepts an optional `unit` key like the CLI, `coverage` accepts `fail_under`, and `mutate` accepts `timeout`.
- `blood-anything setup <project> --write` installs the skill and `.mcp.json`.
- `blood-anything doctor` prints the compiler version and available runtimes; `--json` returns the same as structured `blood`, `version`, `python`, `node`, `cc` and `compiler` fields.
- Errors are plain text on stderr and never wait for input. External commands time out via `--timeout`.

## Failure reasons

| `reason` | Meaning | Next move |
| --- | --- | --- |
| `legacy_state` | State schema is older than 2 | `transfuse --refresh` |
| `missing_port` | `blood/port.blood` is missing | Re-create or run `transfuse --refresh` |
| `stale_recordings` | Source or adapter changed since record | `transfuse --refresh` |
| `unported_units` | Stub or missing function in port | Implement listed units |
| `held_out_failed` | Recording held-out inputs failed | Fix the project or raise `--timeout` |
| `test_timeout` | `blood test` exceeded timeout | Raise `--timeout` |
| `tests_failed` | Recorded, exception, or held-out case mismatched | Read `tests.failures` |

## Adding a language

1. Write `.blood-anything/adapter` (see [adapters.md](adapters.md)).
2. `blood-anything transfuse <project>` records the project.
3. Let the agent fill `blood/port.blood` and gate it.

The adapter is small and mechanical, which is exactly the part an agent is good at writing. No Blood Anything code changes are needed.

## Skill

The repository ships an agent skill at `skills/blood-anything/SKILL.md`.


Blood Anything discovers Python, JavaScript, TypeScript, Go, C, C++, Rust, Ruby, Java, Bash, Lua, Perl and AWK out of the box. Run `blood-anything languages --check` to see which toolchains are available before recording or drafting.


For a compact machine handoff, run `blood-anything status <project> --agent`: it prints one line of JSON with summary counts, port/test/state paths, unported keys, skipped reasons and the suggested next command.


The generated skill recommends `status <project> --agent` as the compact handoff payload alongside `context`.


For a pasted function, use the MCP `snippet` tool or pipe it into `blood-anything snippet --language <lang> --gate --json` or `blood-anything translate - --language <lang> --gate --json` instead of creating a project manually.


For a quick first pass on a supported project, `blood-anything convert <project>` chains record, draft and gate.
