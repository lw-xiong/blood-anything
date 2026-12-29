### feat: add built-in Bash recording

- Bash functions are discovered with argument arity inferred from `$N` usage and recorded through the shell harness as `str` arguments and `str` stdout results, without writing an adapter.
