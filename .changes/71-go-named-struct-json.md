### improvement: resolve package-defined Go structs for JSON drafts
- Scan project Go sources for `type Name struct` definitions and reuse them when drafting local variables of named struct types.
- Unlocks JSON-reading functions that declare `var x CustomModel` or similar package struct types.

