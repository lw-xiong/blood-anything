### improvement: draft Go time parsing and RFC3339 formatting
- Support `time.Parse` for RFC3339, RFC3339Nano and `2006-01-02`, `time.UnixMicro`/`UnixMilli`, and time methods `UTC`, `Format`, `Truncate`, `Sub`, `Before`, `After` on timestamp values.
- Map Go time values to nanosecond timestamps via `std.time.parse_rfc3339`/`parse_date`/`format_rfc3339`; RFC3339 formatting truncates fractional seconds to match Go.
- Unlocks six deterministic time-handling units in carotis.

