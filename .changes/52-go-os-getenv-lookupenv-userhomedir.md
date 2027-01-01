### feat: draft Go os.Getenv, LookupEnv and UserHomeDir with capability wiring
- Translate Go environment reads to `std.os.env`, marking functions and transitive callers `needs { std.sys.Env }`.
- Wrap generated tests for environment-needing functions in `provide { std.sys.Host }`.
- Verified with the new Go environment helper and capability propagation gate test.

