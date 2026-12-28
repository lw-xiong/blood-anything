### feat: Go loop drafts

- Go draft parser now translates `for i := 0; i < n; i++` range loops and `for _, x := range xs` list loops through the shared Python AST translator.
- Go function discovery matches CamelCase names against snake_case adapter keys (`SumTo` matches `sum_to`).
