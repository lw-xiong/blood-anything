### fix: isolate Go switch cases' block locals
- Snapshot declared variables and types around each translated branch, including nested switch-case orelse branches, so block-local variables declared in one case do not leak as assignments into another.
- Carotis port now compiles as a package with 1,308 implemented units (unported stubs still block full gate).

