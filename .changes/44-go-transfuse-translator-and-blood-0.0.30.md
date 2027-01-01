### feat: broaden Go draft translation and support Blood 0.0.30
- Support Blood 0.0.30 in the backend version list, stdlib profiles, docs, CI matrices and tests.
- Draft more Go idioms: cross-file function/constant lookup, named types, multi-value returns, byte/rune and slice conversions, map/slice literals, closures (including `strings.FieldsFunc`, `strings.ContainsFunc`, `sort.Slice`, `sort.SliceStable`), panic-to-`PortError` failures, and pure stdlib calls for sha256/md5/sha1/sha512/hmac, constant-time compare, encoding/hex, encoding/base64, strconv, fmt Sprintf verbs, net/url escaping and path/filepath helpers.
- Avoid quadratic test rendering during `transfuse` preparation by writing `blood/port_tests.blood` once per batch instead of after every unit.
- Verified with Go snippet gates and the new Go closure/sort/crypto/url/path gate test.
