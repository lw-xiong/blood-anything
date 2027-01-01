### refactor: table-drive FindString* regex handlers and cache parsing
- Extract FindStringSubmatch/FindStringSubmatchIndex lowering branches into `FIND_HANDLERS` table lookup.
- Cache anchored regex token/class parsing in `go_regex.py` to speed repeated lowering.

