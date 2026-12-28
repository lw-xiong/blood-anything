### fix: validate the --inputs cases file shape

- `load_extra` now exits with a clear message instead of a traceback when the file is not valid JSON, is not a JSON object, or maps a key to something other than a list of argument lists.
- Covered by a unit test for the three malformed shapes plus a valid round trip.
