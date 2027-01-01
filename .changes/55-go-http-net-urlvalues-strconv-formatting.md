### feat: draft Go HTTP constants, net host/IP helpers, url.Values and strconv formatting
- Map `http.Method*`, `http.Status*` and `CanonicalHeaderKey`; add `net.JoinHostPort`, `SplitHostPort`, `ParseIP` plus IP classification methods.
- Draft `url.Values` literals with `Set` and sorted query `Encode`.
- Map `strconv.FormatFloat` (`f` shortest and fixed precision) and `strconv.Quote`.
- Verified with a combined Go gate test; 20 more 9router-go units ported (1,006/1,521).

