# AGENTS.md

Guidance for coding agents (Claude Code, Codex, Gemini) working in this repository. `CLAUDE.md` imports
this file.

## Project overview

libanaf is a Python library and Typer CLI for the Romanian ANAF e-Factura API (OAuth2, invoice download and
processing, local querying) and the SPV inbox (SPVWS2, browser-cookie session). Entry point: `libanaf/cli/app.py`,
exposed as `libanaf = "libanaf.cli:app"`. It is used by `~/work/cabinet`.

- Domain terms: `GLOSSARY.md`. Use its vocabulary in code, docs and conversation.
- Implementation map (modules, data flows, config, error handling): `docs/architecture.md`.
- Decisions: `docs/adr/` (created when the first one is recorded).
- Code rules a reviewer checks: `CODING_STANDARDS.md`. Read it before writing code in an area you have not touched
  this session.

## Commands

```bash
uv sync --extra cli                                        # Install dependencies (dev group included)
uv run libanaf --help                                      # All commands; each group has its own --help

# Code quality: all four must pass before a task is done
uv run ruff format .
uv run ruff check . --fix
uv run pyrefly check                                       # the only type checker (ADR 0001)
uv run pytest tests/                                       # add -k <name> or ::test_name while iterating; --cov for coverage
git config core.hooksPath .githooks                        # Once per clone: pre-commit = gitleaks, ruff, pyrefly, tests
```

`.githooks/` also runs the Git LFS hooks (the `*.zip` files are in LFS); keep those calls when editing them. CI
(`.github/workflows/ci.yml`, `gitleaks.yml`) runs the same checks plus a full-history gitleaks scan.

## Configuration

- Env prefix `LIBANAF_`, nested delimiter `__` (e.g. `LIBANAF_AUTH__CLIENT_ID`); env file from `LIBANAF_ENV_FILE`
  (default `secrets/.env`). `secrets/.env.example` is the full reference.
- Tokens live in the env file under `LIBANAF_CONNECTION__*`, read and written by `EnvFileTokenStore(env_file())`;
  `get_settings()` caches its own copy, so it is stale after a refresh.
- Systemd units use `secrets/.env.localhost` (`conf/systemd/`, gitignored).

## Invariants

- `get_settings()` is cached; never call it during `ctx.resilient_parsing` (help / tab completion).
- Library code never calls `get_settings()` (ADR 0002): public functions take the settings sub-models they need and
  CLI commands pass them from `ctx.obj`. `tests/test_library_boundary.py` enforces it.
- Consumers import only from the top-level `libanaf` (its `__all__`, ADR 0003); a name cabinet needs is added there.
- Library packages do not import `typer`; display belongs in `libanaf/cli/`. Exception still to clean up:
  `invoices/process.py` prints through a Rich console (imported locally, so `import libanaf` works without `[cli]`).
- Notifications are inert until `LIBANAF_NOTIFICATION__EMAIL_TO` is set; `libanaf/sync_report.py` is the only caller of
  the failure tracker and the alerts, and holds the `email_to` guard.
- `failure_tracker` never raises: I/O errors are logged as warnings so a broken state file cannot mask the original
  sync failure.
- `TokenExpiredError` means the refresh token is dead: send the alert, do not retry.

## Safety

- Never call live ANAF endpoints (e-Factura or SPV) from tests, and not from a local run without the user's approval.
  `spv request` creates a new request at ANAF on every call.
- Tests run offline with fixtures in `tests/fixtures/`. Never commit real tokens, cookies or invoice data outside
  `tests/fixtures/`.
- `secrets/`, `state/` (SPV cookies, failure counter), `dlds/` and `logs/` are gitignored; keep them that way.

## Branches, commits and pull requests

- Branch `<type>/<short-task-name>`, type one of `feat`, `fix`, `docs`, `refactor`, `test`, `chore`.
- Conventional commit subjects (`fix(ubl): accept empty cbc:Name in PartyName`).
- Changes reach `main` only through a GitHub PR; never commit or merge into `main` locally.
- Squash cosmetic or fixup commits before opening a PR.
- PR descriptions summarize the change, list the validation commands run, and link the tracking issue (`Closes #N`).
- A PR that touches `libanaf/` goes through `/code-review` against `main` before you ask for approval; fix its findings
  or list the ones you leave, with the reason, in the PR.
- The user is the sole reviewer and GitHub blocks self-approval, so their "approve and merge" is the approval:
  `gh pr merge <N> --merge --delete-branch`. The `.claude/hooks/require-green-checks.sh` hook denies the merge until
  every CI check on that PR passes.
- A libanaf change that cabinet needs is merged here first; cabinet then picks it up in its own PR.

## Important locations

- `logs/libanaf.log`: rotating log; invoice parse failures show up here as `Invoice <xml>:` errors from `DownloadStore.new_anaf_pdf_path`
  and `Skipping <xml>, parse error` from `DownloadStore.documents`.
- `dlds/`: downloaded e-Factura ZIP/XML/PDF; `dlds/spv/`: SPV PDFs.
- `docs/`: ANAF API PDFs, RO16931 UBL schemas (`ro16931-ubl-1.0.9.zip`), samples.
- `.agent/skills/` (symlinked as `.claude/skills`): project skills.

## Agent skills

### Issue tracker

Issues live in GitHub Issues (`nettucu/libanaf`). Read `docs/agents/issue-tracker.md` before any `gh issue` command:
rtk's condensed `gh issue list` truncates titles and `gh issue view --comments` drops the body, so use its `--json`
recipes.

### Triage labels

Default five-role vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See
`docs/agents/triage-labels.md`.

### Domain docs

Single-context layout: `GLOSSARY.md` + `docs/adr/` at repo root. See `docs/agents/domain.md`.
