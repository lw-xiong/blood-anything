### feat: draft Go path package helpers and exact path.Ext edge cases
- Map `path.Base`, `path.Dir`, `path.Ext`, `path.Clean` and `path.Join` to the existing POSIX path helpers.
- Compute `path.Ext`/`filepath.Ext` from the final dot after the last slash so edge inputs like `.` match Go.
- Verified with the new path-package gate test and existing Go feature tests.
