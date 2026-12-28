### fix: skip string literals and comments when generating mutants

- Operator text inside quoted strings or `//` comments produced identical-semantics mutants that always survived; `mutable_positions` text now masks both before scanning operator pairs.
- Covered by a unit test with operators inside a string and a comment plus one real operator in code.
