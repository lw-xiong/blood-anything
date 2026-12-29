# CI, editor and agent integrations

Use the machine-readable commands so editors, CI and agents all see the same answer.

## GitHub Actions

Write a workflow into a project with `blood-anything ci . --write`, then check it in CI with `blood-anything ci . --check`. The workflow installs the project dependencies, runs `blood-anything gate`, and can add `--wasm` when a WebAssembly target check is required.

## GitLab CI

Copy `examples/integrations/gitlab-ci.yml` into a repository, or run the same commands in any CI image with Python 3.10+:

```sh
python -m pip install blood-anything
blood-anything gate "$CI_PROJECT_DIR"
```

## Pre-commit

Use `examples/integrations/pre-commit.yaml` as a starting point for `.pre-commit-config.yaml`. The hook runs the recorded and held-out gate before commits.

## VS Code tasks

Copy `examples/integrations/vscode-tasks.json` to `.vscode/tasks.json`. Tasks call:

- `blood-anything status <project> --agent` for compact agent-readable state
- `blood-anything next <project> --json` for the top-ranked next action
- `blood-anything gate <project>` for recorded and held-out verification
- `blood-anything snippet <project> --file <file> --language python` for a quick draft

## MCP clients

Copy `examples/integrations/mcp.json` into an MCP client configuration. The `blood-anything mcp` server exposes `status`, `next`, `snippet`, `gate`, `upgrade`, `transfuse`, `draft` and the other CLI surfaces to agents.

## Agent skill

Install or copy `skills/blood-anything/SKILL.md` so coding agents know the `transfuse -> draft -> gate` workflow and the MCP tool names.
