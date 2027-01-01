### improvement: draft Go JSON pointer fields
- Support pointer scalar and pointer struct fields in inline JSON structs, with `nil` checks, nested field access, and `*` dereferences translated through `std.json.Value`.
- Unlocks JSON error and token-usage extraction functions that rely on optional fields.

