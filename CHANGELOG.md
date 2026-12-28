# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-29

### Added

- `bleed` mode: profile a Python workload, pick the hottest function, record behavior, and write Blood stubs and replay tests.
- `transfuse` mode: prepare every recordable Python, JavaScript, and adapter-provided function in a project.
- JavaScript backend: record ES module exports (`.js`, `.mjs`) with a Node.js harness.
- Generic adapter protocol (`.blood-anything/adapter` with `list` and `call` JSON commands) so any programming language can use Blood Anything; Go demo in `examples/godemo`.
- `context` command that prints JSON state for coding agents.
- Generated `blood/AGENTS.md` in every prepared project.
- `gate`, `status`, and `selftest` commands.
- Demo projects in `examples/demo` (Python), `examples/jsdemo` (JavaScript), and `examples/godemo` (Go) with passing Blood ports.
- CI on Linux and macOS, release artifacts, GitHub Pages site, and agent skill.
- Community files: contributing guide, code of conduct, security policy, issue and PR templates, support guide, roadmap, citation file.

[Unreleased]: https://github.com/lw-xiong/blood-anything/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/lw-xiong/blood-anything/releases/tag/v0.1.0
