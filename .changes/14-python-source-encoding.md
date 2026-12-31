### fix: honor Python source encoding during discovery, recording and drafting
- Parse source bytes so Python applies its own encoding rules, including UTF-8 BOMs and declared encodings.
- Preserve non-ASCII literals and skip invalid encoding declarations instead of silently misreading them.
- Regression tests cover BOM, Latin-1 identifiers, CP1251 literals and invalid encoding declarations.
