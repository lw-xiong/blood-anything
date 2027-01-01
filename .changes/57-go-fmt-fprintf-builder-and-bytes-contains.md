### feat: draft fmt.Fprintf into builder pushes and bytes.Contains helpers
- Lower `fmt.Fprintf(&b, format, args...)` to builder `push_str` using the existing Sprintf verb expansion.
- Map `bytes.Contains`/`HasPrefix`/`HasSuffix`/`Equal` over byte slices and strings.
- Verified with a Go gate test; +8 units on the 9router-go copy (1,041/1,521).

