### feat: evaluate append on constant slices in Go constants
- Fold `append([]T{...}, other...)` spread expressions for constant slice lookups.

