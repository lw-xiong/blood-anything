# Status

Measured corpus inventory from `corpus/` (tool 0.3.1):

| Corpus project | Sources | Port present |
| --- | --- | --- |
| arithmetic | app.py | yes |
| classes | app.py | yes |
| errors | app.py | yes |
| js_math | app.js | yes |
| maps | app.py | yes |

## Capability matrix

| Language | Recording | Draft | Structured types | Async |
| --- | --- | --- | --- | --- |
| python | yes | yes | yes | record only |
| javascript | yes | yes | map/str + null | record only |
| typescript | yes | yes | interfaces/maps | record only |
| go | yes | yes | structs/pointers | no |
| c | yes | yes | no | no |
| rust | yes | yes | structs/enums/Option/Result | no |
| ruby | yes | yes | no | no |
| cpp | yes | yes | no | no |
| java | yes | yes | classes/records | record only |
| bash | yes | no | no | no |
| lua | yes | yes | no | no |
| perl | yes | yes | no | no |
| awk | yes | no | no | no |
| php | yes | yes | arrays/objects | no |
| csharp | yes | yes | classes/records | record only |
| kotlin | yes | yes | classes/records | no |
| swift | yes | yes | structs/classes | no |
| powershell | yes | no | hashtables | no |

Run the full suite for current test counts and gate evidence: `python -m unittest discover -s tests -v`.
Regenerate this file with `python3 scripts/generate_status.py`.
