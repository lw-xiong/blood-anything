### fix: lower Go parameter reassignment and statement-level if branches
- Mark parameters as declared after shadowing so reassignments mutate the local binding.
- Emit non-terminating `if` statements without moving following statements into their else branch.

