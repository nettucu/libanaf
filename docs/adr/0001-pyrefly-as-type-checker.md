---
status: accepted
---

# Use pyrefly as the type checker

Pyrefly is the project's only type checker, in the editor and on the command line (`uv run pyrefly check`,
configured under `[tool.pyrefly]` in `pyproject.toml`, covering `libanaf` and `tests`). It is pinned through the `dev`
dependency group in `uv.lock`. We do not run pyright or ty alongside it.

## Why

Same choice as `~/work/cabinet` (its ADR 0013): it finds the real bugs without pyright's pydantic false positives,
the editor shows what the gate reports, and it runs in well under a second without Node. On adoption it found a real
crash: `collect_documents` compared `date` with `datetime` when called with a `datetime` filter.

## Consequences

- `libanaf` and `tests` are kept at zero errors; `.githooks/pre-commit` and the `ci` workflow run `pyrefly check`.
- Suppressions name the checker and the rule with a reason: `# pyrefly: ignore[<rule>]  # why`, never a bare
  `# type: ignore` (the hook and CI reject it).
