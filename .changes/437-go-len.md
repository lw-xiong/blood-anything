### fix: draft Go len calls with byte semantics

- Go drafts now parse `len(x)` calls (including inside scalar conversions) and translate strings/lists/maps through Blood length, with Go string byte-length semantics.
