# Coding standards

Rules a reviewer checks by judgement. Rules a tool enforces live in its config, not here: formatting, the
120-character limit, double quotes and imports in `ruff.toml`, types in `[tool.pyrefly]` (ADR 0001), secrets and
personal data in `.gitleaks.toml`.

## Python

- **Version**: Python 3.11+; use current language features and `collections.abc` types. A parameter the function only
  reads takes the covariant type (`Sequence`, `Mapping`), not `list` / `dict`.
- **Types**: hints on every argument and return, and on variables where they add clarity.
- **Docstrings**: Google or NumPy style on every function, with Args / Returns / Raises sections.
- **Strings**: f-strings for every formatted message. Console messages carry unicode emojis (Rich).
- **Imports**: local imports where feasible; required in `libanaf/ubl/` to avoid circular imports in the UBL dispatch.
- **Reuse**: never duplicate logic. Check for an existing helper first; if reusing it needs a refactor, ask.
- **Layers**: library code (`libanaf/invoices/`, `libanaf/auth/`, `libanaf/spv/`, `libanaf/ubl/`) raises exceptions
  from `libanaf/exceptions.py` and leaves printing to the CLI layer, which catches and renders. New code does not
  add Rich output to library modules.
- **UBL models**: follow the UBL 2.1 / RO16931 schema cardinality, not one supplier's XML. An element the schema
  allows empty or optional is `str | None` / `Optional`, and every reader handles `None`.
- **Money**: UBL discount math per `GLOSSARY.md` (Line extension amount, Allowance). New aggregation code uses
  `Decimal` (as `product_summary.py`); the parsed UBL models still carry `float`.
- **Dependencies**: a new one only when the standard library and installed packages cannot do the job, justified in
  the commit message.

## Tests

- Pytest, offline. Mock `httpx` / ANAF calls; never hit live endpoints.
- New code in a module keeps its coverage at 85% or more.
- UBL parse fixes add the minimal failing XML (anonymised) to `tests/fixtures/` and a test that parses it.
- Patch where the name is looked up (`libanaf.invoices.list.get_settings`), not where it is defined.
