### improvement: declare Go named result variables in drafted bodies
- Parse grouped and per-name named Go results and prepend local declarations for supported scalar/collection types when referenced by the body, so assignments and explicit returns resolve.

