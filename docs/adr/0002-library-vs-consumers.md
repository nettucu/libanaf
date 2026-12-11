---
status: accepted
---

# Library vs consumers

`libanaf/` (everything outside `libanaf/cli/`) is the library: the ANAF protocols and the domain. Its consumers are
the CLI (`libanaf/cli/`) and other applications such as cabinet. The library never decides how it is run, displayed
or configured; consumers do.

## Decisions

- **The library holds:** OAuth operations without a browser or server (`OAuthFlow`: authorization URL, code
  exchange), the e-Factura client (`EFacturaClient`: list Messages, download a ZIP, `xml2pdf`, token refresh), the SPV
  client, the UBL models, the local download store, the download / process flows that return outcomes, and the Sync
  failure reporter.
- **Consumers hold:** Typer, Rich, opening a browser, the local OAuth callback server and its TLS certificate, loading
  the env file, and choosing where tokens are stored. `auth/server.py`, `auth/tls.py` and `webbrowser` move to
  `libanaf/cli/`.
- **Settings are passed in.** Library code never calls `get_settings()`; public functions take the settings
  sub-models they need (`EFacturaSettings`, `AuthSettings`, `RetrySettings`, ...). `get_settings()` stays in
  `libanaf.config` as a loader that only consumers call (the CLI through `ctx.obj`).
- **Tokens go through a `TokenStore`** (`load()`, `save(token)`), with an env-file adapter (CLI and cabinet share the
  same `.env`) and an in-memory adapter for tests. `save_tokens` no longer reads `LIBANAF_ENV_FILE` itself.
- **Every token ANAF issues is saved by the library before it is used.** ANAF rotates the refresh token on every
  issue, so a token that is received but not saved forces a browser re-authentication. `OAuthFlow.exchange_code()`
  and the `EFacturaClient` refresh both save through the store, and a failed save raises instead of being logged.
- **No compatibility shims.** The user's own applications are the only consumers: an interface change in the
  library lands together with the matching consumer PR (cabinet depends on `../libanaf` as an editable path).
- **Enforced by a test.** A pytest walks the imports of `libanaf/` outside `libanaf/cli/` and fails on `typer`,
  `rich`, `webbrowser`, `werkzeug` or a `get_settings` call.

## Why

The library had absorbed consumer decisions: `AnafAuthClient` mixed the OAuth protocol with a browser, a werkzeug
server and env-file writes, so cabinet built the whole client only to reach `client.oauth`. Settings were read deep
inside `list` / `download` / `process`, which forced tests to patch `get_settings` where it is looked up, and Rich
imports in `libanaf/invoices/` made `import libanaf` fail without the `[cli]` extra.

## Consequences

- #4 implements the e-Factura part (`EFacturaClient`, `OAuthFlow`, `TokenStore`, moving the CLI-only modules);
  removing `get_settings()` from the rest of the library is a separate issue.
- Cabinet's `/anaf/auth/start` and `/anaf/auth/callback` switch to `OAuthFlow` with an env-file `TokenStore`.
- The import test replaces the "patch where the name is looked up" workaround as library code stops calling
  `get_settings()`.
