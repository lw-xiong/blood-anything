### feat: draft Go key-only map range loops

- Go drafts now translate `for k := range m` over map arguments into Blood `.keys()` iteration while slice ranges keep index iteration.
