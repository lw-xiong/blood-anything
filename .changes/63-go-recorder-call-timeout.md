### fix: bound each Go recorder sample call
- Run each generated Go recorder call in a goroutine with a 2-second wait, so one hanging sample no longer times out the whole package.
- Skipped hung samples are omitted; other functions in the same package still record.

