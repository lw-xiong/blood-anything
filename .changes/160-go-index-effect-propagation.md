### feat: propagate Go bounds-check failures
- Emit bounds checks and `fails { PortError }` for all drafted Go functions, propagate via `?`, and mutate Go for-loop vars through while lowering.

