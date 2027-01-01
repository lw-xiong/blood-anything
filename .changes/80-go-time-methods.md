### improvement: draft Go time.Duration methods and Time.Zone
- Support `Seconds`, `Minutes`, `Hours`, `Milliseconds`, `Microseconds`, and `Nanoseconds` on translated durations (i64 nanoseconds).
- Support `time.Time.Zone()` returning `(zone, offsetSeconds)` using `std.sys.Clock.zone_offset`.

