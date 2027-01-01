### feat: draft Go net/url.Parse fields, Hostname/Port and query accessors
- Translate `url.Parse` into a `(scheme, host, path, raw query, fragment)` tuple with `bool` ok status.
- Draft `URL.Scheme/Host/Path/RawQuery/Fragment`, `URL.IsAbs()`, `Hostname()`, `Port()`, and `Query().Get/Has`.
- Verified with the new Go net/url gate test.

