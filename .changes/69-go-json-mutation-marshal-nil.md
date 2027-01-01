### improvement: draft Go map mutation, JSON re-encoding and nil map arguments
- Support assigning and deleting entries in `map[string]any` JSON values, rebuild the object, and encode `json.Marshal` with sorted keys to match Go's encoding/json output.
- Support `jsontext.Value` variables and comparisons of JSON values against `nil`.
- Translate bare `nil` arguments to `Map.new()` so helpers expecting a map accept nil input.

