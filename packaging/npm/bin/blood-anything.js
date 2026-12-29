#!/usr/bin/env node
const { spawnSync } = require("child_process");
const python = process.env.BLOOD_ANYTHING_PYTHON || "python3";
const result = spawnSync(python, ["-m", "blood_anything", ...process.argv.slice(2)], { stdio: "inherit" });
if (result.error) {
  console.error("blood-anything: install the Python package first: python3 -m pip install blood-anything");
  console.error(`blood-anything: failed to run ${python}: ${result.error.message}`);
  process.exit(127);
}
process.exit(result.status === null ? 1 : result.status);
