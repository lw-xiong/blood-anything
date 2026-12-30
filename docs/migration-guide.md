# Migration guide

1. `blood-anything scan <project> --json` and `analyze` to rank candidates.
2. `transfuse <project> --from-tests --pin-clock -- your-test-command --` for Python/Node suites, or normal `transfuse`.
3. `draft <project>`; resolve any `unresolved dependency: <name>` diagnostics by porting helpers/public units or writing the function.
4. `gate <project> --junit gate.xml --sarif gate.sarif`; fix failures until clean.
5. For apps: `app record`, `app replay --fallback`, `rollout --check`, `shadow-proxy`, then `app lift`.
6. Contract workflow: `contracts --infer`, review, `contracts --accept`, then gate.

See [STATUS.md](STATUS.md), [reference.md](reference.md), and [integrations.md](integrations.md).
