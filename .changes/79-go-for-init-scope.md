### fix: keep Go for-init declarations visible inside the generated while loop
- Translate non-simple C-style `for` init in the current scope and restore it after the generated `while`, so loop variables and post/condition expressions resolve.
- Keep closure statement lists in a single declaration scope.

