---
status: accepted
---

# The public interface is the top-level `libanaf` package

Consumers (cabinet, scripts) import only names listed in `libanaf.__all__`: `from libanaf import SpvClient`. Every
other module path, sub-package `__init__`s included, is internal and may move without notice.

## Decisions

- **One level.** The top level is the interface, not `libanaf.invoices` / `libanaf.spv`: one place to look, and moving
  a name between sub-packages stays internal.
- **`__all__` is the list.** A name a consumer needs is added there, in the same change as the consumer's import.
- **The CLI is a consumer too, but in-tree.** `libanaf/cli/` may keep importing internal modules: it moves together
  with them.

## Why

Cabinet imported `libanaf.spv.archive`, `libanaf.invoices.store`, `libanaf.config`, ... directly, so every internal
move (#4, #5) broke it.

## Consequences

- `import libanaf` loads the whole library (e-Factura, SPV, UBL). It does not need the `[cli]` extra.
- Settings sub-models, exceptions and outcome types are part of the interface, since public functions take or return
  them.
