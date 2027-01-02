### feat: lower Go struct slices and Option-backed pointers
- Support struct fields with slices/maps/time/pointers and zero-fill omitted fields.
- Lower Go `&x`, `*p`, nil pointer comparisons, pointer-return helpers, and `strconv.ParseInt` bases.

