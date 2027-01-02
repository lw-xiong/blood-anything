### feat: lower Go os.IsNotExist and os.Rename
- Map missing-file checks to inverted stat success and Rename to std.sys.Fs.rename.
- Fix os.Stat failure tuple to include file mode slot.

