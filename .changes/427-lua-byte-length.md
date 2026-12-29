### fix: translate Lua string length with byte semantics

- Lua `#s` drafts now use Blood string byte length (`.len()`) instead of character count, matching Lua semantics on held-out Unicode inputs.
