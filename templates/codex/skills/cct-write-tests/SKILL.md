---
name: cct-write-tests
description: Add focused tests in the project's existing framework, including regressions, boundaries and failure cases. Use when writing or improving test coverage.
---

# Write tests

1. Read the applicable `AGENTS.md`, CI commands and two or three nearby tests. Reuse their helpers, naming, fixtures and framework. If subagents are available and delegation is allowed, `cct-test-writer` can handle a bounded test file or module.
2. List observable behaviour to cover: the ordinary case, meaningful boundaries and errors. For a bug fix, first run a regression test that fails for the expected reason.
3. Use deterministic inputs and local fake time, network or randomness where appropriate. Avoid testing implementation details unless they are contractual. Do not add a dependency or call live systems without approval. Cover one distinguishable behaviour per test.
4. Run the new tests, then the surrounding suite. Do not delete, skip or weaken an existing assertion to get a pass. If production code needs work outside the requested scope, report it.
5. Report files changed, covered behaviour, exact commands and observed results, plus intentionally untested cases.
