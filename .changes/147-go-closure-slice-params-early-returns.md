### feat: support Go closure slice parameters and loop early returns
- Split closure parameter names from bracket types such as `flags []int`.
- Lower closure `return` inside loops to result assignment and break.

