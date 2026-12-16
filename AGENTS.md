# AGENTS.md

libanaf is a Python library and Typer CLI for the Romanian ANAF e-Factura API and the SPV inbox, consumed by
`~/work/cabinet` through the top-level `libanaf` package (ADR 0003).

## Docs

- `GLOSSARY.md`: domain vocabulary; use its terms in code, docs and conversation.
- `docs/architecture.md`: modules, data flows, configuration, error handling. Read its **Invariants** before touching
  settings, the library/CLI boundary or sync monitoring.
- `CODING_STANDARDS.md`: read before writing code in an area you have not touched this session.
- `docs/adr/`: decisions.
- `docs/agents/issue-tracker.md`: read before any `gh issue` command (rtk's condensed output truncates issues).
- `docs/agents/pull-requests.md`: read before branching, committing or opening a PR.

## Commands

```bash
uv sync --extra cli                    # dependencies, dev group included
git config core.hooksPath .githooks    # once per clone: gitleaks, ruff, pyrefly, tests on commit

# all four pass before a task is done
uv run ruff format .
uv run ruff check . --fix
uv run pyrefly check                   # the only type checker (ADR 0001)
uv run pytest tests/
```

## Safety

- Changes reach `main` only through a GitHub PR; commit and merge on a branch.
- Call live ANAF endpoints (e-Factura or SPV) only from a local run the user approved; tests run offline on
  `tests/fixtures/`. `spv request` creates a new request at ANAF on every call.
- Real tokens, cookies and invoice data stay in the gitignored `secrets/`, `state/`, `dlds/` and `logs/`; only
  anonymised data goes into `tests/fixtures/`.
