### fix: label TypeScript units as typescript in scan output

- `scan_js_units` labelled every `.ts`/`.mts` unit as `javascript`; it now reports `typescript`, so coverage rows and scan output distinguish the two.
- Covered by a test scanning one `.ts` and one `.js` file.
