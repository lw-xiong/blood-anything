### feat: draft Rust string byte and character counts

- Rust drafts now translate `s.len() as i64` to Blood string byte length and `s.chars().count() as i64` to character count; `as` casts and these postfix methods parse without an adapter.
