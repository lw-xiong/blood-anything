### improvement: draft Go uuid SHA1 derivation and parse checks
- Resolve package-level `uuid.MustParse("...")` UUID constants.
- Translate `uuid.NewSHA1` to UUIDv5 over SHA1 and `uuid.Parse` to canonical UUID validation with `.String()` support.
