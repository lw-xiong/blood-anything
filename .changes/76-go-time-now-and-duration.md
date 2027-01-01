### improvement: draft Go time.Now, time.Since, time.Until and Unix conversions
- Translate `time.Now`, `time.Since`, `time.Until`, and `time.Unix` using `std.time.wall_ns` with the `std.sys.Clock` capability.
- Support `Unix`, `UnixMilli`, `UnixMicro`, `UnixNano`, `IsZero`, and `Add` on times.
- Fix `fmt` hex blocks to open with `({` so hex formatting inside string interpolation emits valid Blood.

