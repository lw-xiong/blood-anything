### improvement: draft Go pointer locals and named map literals
- Declare pointer-typed scalar locals as nullable JSON values and resolve dereferences using their element type.
- Discover package `type Name map[K]V` aliases and translate `Name{}` to a typed empty map.

