### feat: draft Python list comprehensions

- Python drafts translate `return` of single-generator list comprehensions over scalar lists or `range`, including optional `if` filters, into a typed `Vec` loop.
- Multiple generators, async comprehensions and map comprehensions stay unsupported and are reported.
