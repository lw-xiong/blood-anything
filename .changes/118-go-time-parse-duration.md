### feat: lower simple Go time.ParseDuration numeric values
- Parse single-component decimal durations (s/ms/us/ns/m/h) into i64 nanoseconds; unsupported forms return false like ParseDuration errors.

