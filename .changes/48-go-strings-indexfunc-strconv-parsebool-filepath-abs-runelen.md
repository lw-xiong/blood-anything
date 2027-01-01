### feat: add Go string IndexFunc, strconv ParseBool/FormatUint, filepath slash/abs and utf8.RuneLen
- Lower `strings.IndexFunc` closures to a byte-index scan and support `strconv.FormatUint` base-10 plus `strconv.ParseBool` error tuples.
- Map `filepath.ToSlash`/`FromSlash` as identity on POSIX, `filepath.IsAbs` to the path flavor predicate, and `utf8.RuneLen` to UTF-8 length rules.
- Verified with the new Go helper gate test.
