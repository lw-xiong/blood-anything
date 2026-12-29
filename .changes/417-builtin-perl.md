### feat: add built-in Perl recording and drafting

- Perl subroutines are discovered with arity inferred from `@_`/`shift`/`$_[N]`, recorded through a generated JSON::PP Perl harness, drafted for simple scalar/conditional bodies, and gated without writing an adapter.
