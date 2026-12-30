# Editor and Git hook setup

## VS Code and Cursor

Open the project folder and use the integrated terminal for the offline loop:

```sh
blood-anything status . --agent
blood-anything draft .
blood-anything gate . --junit gate-junit.xml --sarif gate.sarif
```

For MCP-aware clients, copy `.mcp.json` from `blood-anything setup . --write` into the client configuration. The same server can run over HTTP/SSE for remote editors:

```sh
blood-anything mcp --http 127.0.0.1:8765
```

Point the client at `http://127.0.0.1:8765/mcp` (JSON-RPC POST) or `http://127.0.0.1:8765/sse` (SSE endpoint discovery). Resources expose `reference.md`, `how-it-works.md`, `roadmap-research.md` and `integrations.md`; prompts include `migrate_project` and `review_pr`.

Example `.vscode/tasks.json`:

```json
{
  "version": "2.0.0",
  "tasks": [
    {"label": "blood: gate", "type": "shell", "command": "blood-anything gate . --junit gate-junit.xml --sarif gate.sarif", "problemMatcher": []},
    {"label": "blood: status", "type": "shell", "command": "blood-anything status . --agent", "problemMatcher": []}
  ]
}
```

## JetBrains / Vim / Emacs

Use the CLI or MCP server above; no editor plugin is required. Vim and Emacs users can map a command to `blood-anything gate .` and open `gate.sarif` in any SARIF viewer.

## Pre-commit hook

The repository ships `.pre-commit-hooks.yaml`:

```yaml
repos:
  - repo: https://github.com/lw-xiong/blood-anything
    rev: v0.3.1
    hooks:
      - id: blood-anything-gate
```

The hook runs `blood-anything gate` on the repository containing Blood projects. For monorepos, pass per-project hooks with `args: [path/to/project]` or run gate in your CI workflow.

## GitHub Actions

Use the composite action from this repository (`action.yml`):

```yaml
- uses: lw-xiong/blood-anything@v0.3.1
  with:
    project: .
    held-out: 8
```

It installs blood-anything, runs the gate and uploads `gate-junit.xml` and `gate.sarif`. `blood-anything ci . --write` can also write a standalone workflow.
