### fix: list ir, upgrade, transfuse --only and doctor in the generated setup skill

- The agent skill written by `setup` still stopped at the old command list; it now tells agents to inspect IR, run `upgrade`, record one unit with `transfuse --only` and check `doctor`.
- Covered by assertions on the generated SKILL.md.
