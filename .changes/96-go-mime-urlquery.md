### improvement: draft Go mime, url.ParseQuery, and path.Match helpers
- Lower `mime.TypeByExtension` to a common extension table, `url.ParseQuery` to a `(urlvalues, bool)` map with `Values.Get`, and `path.Match` to a simple glob matcher.

