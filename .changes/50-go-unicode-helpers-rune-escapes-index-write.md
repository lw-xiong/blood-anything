### feat: draft Go unicode helpers, rune escape literals and constant index assignments
- Map `unicode.IsLetter`, `unicode.IsDigit`, `unicode.IsSpace`, `unicode.ToUpper` and `unicode.ToLower` to Blood text character helpers.
- Decode `\x`, `\u`, `\U`, octal and extra single-character rune escapes in Go tokens.
- Emit typed `u64` indexes for constant list/bytes assignment targets.
- Verified with the new Go unicode/rune gate test.
