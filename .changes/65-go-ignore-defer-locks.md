### improvement: ignore deferred cleanup and mutex calls in Go drafts
- Skip `defer` statements and no-argument `Lock`/`Unlock`/`RLock`/`RUnlock` call statements during Go drafting; single-threaded migrations do not need lock pairing and cleanup defers cannot be represented directly.
- Reclassifies dozens of stubs from unsupported statements/call statements to their real remaining blockers (mostly time/rand/structs).

