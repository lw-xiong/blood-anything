### fix: reject integers outside the i64 range during type detection

- `type_name` now returns no type for integers outside `[-2**63, 2**63)`, so custom inputs or literals that would not compile as Blood `i64` values are skipped instead of producing invalid tests.
- Covered by boundary assertions for the largest and smallest signed 64-bit integers.
