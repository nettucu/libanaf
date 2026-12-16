# libanaf Architecture

## 1. Overview

libanaf is a modular Python package (≥3.11) that exposes both a **library API** and a **Typer CLI** for interacting with the Romanian ANAF e-Factura system. The library layer (`libanaf/`) has no CLI dependencies; the CLI layer (`libanaf/cli/`) imports from the library and adds Typer commands, Rich output, and user-facing error handling.

---

## 2. Module Map

```
libanaf/
├── __init__.py              # The public interface (ADR 0003): consumers import only names in __all__
├── config.py                # Settings(BaseSettings) — env prefix LIBANAF_, nested delimiter __
├── exceptions.py            # AnafException → AnafRequestError → AnafMessageError, AuthorizationError → TokenExpiredError, TokenStoreError
├── types.py                 # Shared types: Filter enum (E/T/P/R)
├── failure_tracker.py       # Persistent JSON failure counter for sync monitoring
├── notifications.py         # Email alerts via smtplib (STARTTLS + auth for Gmail)
├── sync_report.py           # report_sync(): SyncOutcome or exception → counter, alerts, exit code
│
├── auth/
│   ├── __init__.py          # Re-exports: OAuthFlow, TokenStore, EnvFileTokenStore, MemoryTokenStore
│   ├── oauth.py             # OAuthFlow — authorization URL + code exchange (no browser, no server); saves the token
│   └── tokens.py            # TokenStore port; EnvFileTokenStore (LIBANAF_CONNECTION__* keys), MemoryTokenStore
│
├── cli/
│   ├── app.py               # Root Typer app; @app.callback() guards get_settings()
│   ├── auth.py              # `auth` command (browser + callback server + OAuthFlow), `show-token`, `test-tls-server`
│   ├── callback_server.py   # OAuthCallbackServer — werkzeug + TLS local redirect server
│   ├── tls.py               # ensure_tls_cert() — self-signed cert for the callback server
│   └── invoices/
│       ├── __init__.py      # Typer sub-app: registers list/show/summary/prod-summary/download/process/render-pdf
│       ├── list.py          # `invoices list` — fetches and displays message list in a Rich table
│       ├── show.py          # `invoices show` — displays matching invoices
│       ├── summary.py       # `invoices summary` — tabular invoice summary
│       ├── product_summary.py  # `invoices prod-summary` — product-level summary
│       ├── download.py      # `invoices download` — download ZIPs from ANAF
│       ├── process.py       # `invoices process` — unzip + ANAF xml2pdf conversion
│       └── pdf_render.py    # `invoices render-pdf` — local PDF rendering via ReportLab
│
├── invoices/
│   ├── __init__.py          # Public API via __all__
│   ├── client.py            # EFacturaClient (list_messages, download_zip, xml2pdf, token refresh), EFacturaMessage
│   ├── download.py          # download() → SyncOutcome; fetches ZIPs, skips already-downloaded IDs
│   ├── process.py           # process_invoices() → ProcessOutcome; unzip, extract XML, call ANAF xml2pdf API
│   ├── store.py             # DownloadStore: the dlds/ layout (ZIPs, extract, ANAF and local PDFs, documents())
│   ├── summary.py           # SummaryRow, build_summary_rows(), summarize_invoices()
│   ├── product_summary.py   # ProductSummaryRow, build_product_summary_rows(), summarize_products()
│   ├── common.py            # Shared helpers: ensure_date_range(), DateValidationError
│   └── _retry.py            # anaf_retrying() — tenacity retry on transport errors, 5xx and 429
│
└── ubl/
    ├── __init__.py          # Public API via __all__
    ├── ubl_document.py      # UBLDocument (pydantic-xml base), parse_ubl_document() dispatcher
    ├── invoice.py           # Invoice model
    ├── credit_note.py       # CreditNote model
    ├── cac.py               # UBL CAC namespace elements
    └── ubl_types.py         # Namespace map
```

---

## 3. Key Data Flows

### Auth flow
```
libanaf auth
  → OAuthFlow.authorization_url() → browser opens it
  → OAuthCallbackServer (werkzeug + TLS on localhost:8000) receives code + state; CLI checks state
  → OAuthFlow.exchange_code() → EnvFileTokenStore saves the token to the env file, then returns it
```

### Invoice download
```
libanaf invoices download
  → one EFacturaClient for the run (refreshes an expired token, saving it before the request continues)
  → EFacturaClient.list_messages() [ANAF listaMesajeFactura] → list[EFacturaMessage]
  → compares message IDs against already-downloaded files in dlds/
  → downloads missing ZIPs from ANAF descarcare endpoint
  → stores as {id}.zip in settings.storage.download_dir (default: dlds/)
```

### Invoice processing
```
libanaf invoices process
  → DownloadStore.extract(): unzips members not yet extracted (skips semnatura*)
  → DownloadStore.xmls_without_anaf_pdf(): by file name, no XML parsing
  → calls ANAF xml2pdf endpoint → saves PDF alongside XML (written as .pdf.part, then renamed)
  → process_invoices() returns ProcessOutcome (converted, already_converted, failed ZIP/XML → reason)
    or raises TokenExpiredError / TokenStoreError
  → sync_report.report_process() chooses the exit code
```

`report_process()` does not touch the Sync failure counter (systemd runs `process` only after a `download` that
exited 0, and the next run retries every XML still without a PDF). Exit 0 when every XML has its PDF; 1 when a ZIP
or XML failed or the run failed; 2 on a configuration error. `TokenExpiredError` and `ConfigurationError` alert at
once, as for download.

### Local querying (show / summary / prod-summary / render-pdf)
```
DownloadStore(dlds/).documents(invoice_number, supplier_name, start_date, end_date)
  → globs *.xml
  → parse_ubl_document() in parallel (8 threads), no cache (~1 s for 1300 XMLs)
  → filters: invoice_number, supplier_name, date range
  → returns list[Invoice | CreditNote]
DownloadStore.local_pdf(doc) → the stored {document_stem}_local.pdf, rendered first if missing
```

`libanaf/invoices/store.py` is the only module that knows the `dlds/` file names; its docstring lists the layout.
ZIPs are `{message_id}.zip`; the older `{id_solicitare}.zip` / `efactura_{id_solicitare}.zip` names survive only in
the archived `dlds/2023/` and `dlds/2024/` folders, which nothing reads.

### Sync failure notification
```
invoices download (CLI)
  → download() returns SyncOutcome or raises
  → report_sync(result, settings.notification, state_file) → exit code
      → TokenExpiredError: send_token_expired_alert(), exit 1
      → ConfigurationError (e.g. no CIF): send_configuration_error_alert(), exit 2
      → other exception: record_sync_failure(), exit 1
      → SyncOutcome with failed Messages: record_sync_failure(), exit 0
      → SyncOutcome without failures: record_success(), exit 0
      → counted failure: send_sync_failure_alert() once per streak, first run with count >= threshold
```

---

## 4. Configuration

Settings are loaded via `pydantic-settings` with env prefix `LIBANAF_` and nested delimiter `__`:

| Section | Key example | Env var |
|---|---|---|
| `auth` | `client_id` | `LIBANAF_AUTH__CLIENT_ID` |
| `connection` | `access_token` | `LIBANAF_CONNECTION__ACCESS_TOKEN` |
| `efactura` | `message_list_url` | `LIBANAF_EFACTURA__MESSAGE_LIST_URL` |
| `storage` | `download_dir` | `LIBANAF_STORAGE__DOWNLOAD_DIR` |
| `retry` | `count` | `LIBANAF_RETRY__COUNT` |
| `log` | `file` | `LIBANAF_LOG__FILE` |
| `notification` | `email_to` | `LIBANAF_NOTIFICATION__EMAIL_TO` |
| `notification` | `smtp_host` | `LIBANAF_NOTIFICATION__SMTP_HOST` |
| `notification` | `smtp_port` | `LIBANAF_NOTIFICATION__SMTP_PORT` |
| `notification` | `smtp_user` | `LIBANAF_NOTIFICATION__SMTP_USER` |
| `notification` | `smtp_password` | `LIBANAF_NOTIFICATION__SMTP_PASSWORD` |
| `notification` | `sync_failure_threshold` | `LIBANAF_NOTIFICATION__SYNC_FAILURE_THRESHOLD` (old name `..._NETWORK_FAILURE_THRESHOLD` still accepted) |
| `state` | `state_file` | `LIBANAF_STATE__STATE_FILE` |

The env file path defaults to `secrets/.env` and is overridden by `LIBANAF_ENV_FILE`.
`get_settings()` is `@lru_cache`; tokens are read and written through `EnvFileTokenStore(env_file())`, not through
the cached settings.

Notifications are **disabled by default** (`email_to` is unset). Set `LIBANAF_NOTIFICATION__EMAIL_TO` to activate. See `secrets/.env.example` for a complete reference.

---

## 5. External Dependencies

| Library | Purpose |
|---|---|
| `httpx2` | Async HTTP client |
| `authlib` | OAuth2 Authorization Code flow |
| `pydantic-settings` | Typed configuration from env vars |
| `pydantic-xml` | UBL XML deserialization |
| `lxml` | XML schema validation |
| `tenacity` | Retry with exponential backoff |
| `flask` | Local HTTPS callback server for OAuth |
| `cryptography` / `pyOpenSSL` | Self-signed TLS cert for OAuth callback |
| `reportlab` | Local PDF rendering from UBL XML |
| `typer` | CLI framework *(optional — `libanaf[cli]`)* |
| `rich` | Terminal tables and formatting *(optional — `libanaf[cli]`)* |

---

## 6. Error Handling

- `AnafException` — base
  - `AnafRequestError` — HTTP or API-level errors (ANAF returned `"eroare"`)
    - `AnafMessageError` — ANAF refused one Message's download (`message_id`, `eroare`); fails only that Message
  - `AuthorizationError` — OAuth flow failures
    - `TokenExpiredError` — no token, or the refresh token is refused; hard re-auth via `libanaf auth` is required
  - `TokenStoreError` — a token ANAF issued could not be saved; the run stops
  - `ConfigurationError` — a required setting is missing (e.g. no CIF); also a `ValueError`
- Retry policy: `anaf_retrying()` (tenacity) — exponential backoff on transport errors, 5xx and 429 (not other 4xx);
  configured via `settings.retry.*`
- CLI layer catches library exceptions and prints user-friendly messages via Rich before exiting with non-zero code

### Sync failure notifications (`report_sync()`)

`download()` does no monitoring: it returns a `SyncOutcome` (`listed`, `already_present`, `downloaded`, `failed`
Message ID → reason) or raises. `sync_report.report_sync()` takes either and decides:

| Result | Counter | Alert | Exit |
|---|---|---|---|
| Every Message present or downloaded | reset | — | 0 |
| Some Messages failed | +1 | at threshold, lists failed IDs | 0 (warning) |
| `AnafRequestError` / other exception | +1 | at threshold, with the exception | 1 |
| `TokenExpiredError` | untouched | immediately | 1 |
| `ConfigurationError` | untouched | immediately | 2 |

The threshold alert fires once per streak, on the first run whose count is at or past `sync_failure_threshold`
(default 5), and carries the real count; the state file's `alerted` flag stops repeats until a success resets it. Counter and alerts are inert while `email_to` is unset. A non-zero exit stops the systemd unit before
`invoices process`.

Counter is persisted in a JSON file (`settings.state.state_file`, default `state/sync_state.json`) so it survives across systemd restarts.

---

## 7. CLI Commands

```
libanaf
├── auth          — start OAuth2 flow, with retry loop
├── show-token    — decode and display JWT claims from stored access token
└── invoices
    ├── list          — list available messages from ANAF (last N days)
    ├── show          — display matching locally-stored invoices
    ├── summary       — tabular summary (supplier, date, totals)
    ├── prod-summary  — product-level summary with discount allocation
    ├── download      — download new ZIPs from ANAF
    ├── process       — unzip + convert XML→PDF via ANAF api
    └── render-pdf    — generate PDF locally from UBL XML (no ANAF call)
```

---

## 8. Invariants

- `get_settings()` must never be called during `ctx.resilient_parsing` (tab-completion / help generation).
- Library code never calls `get_settings()` (ADR 0002): it takes settings sub-models as arguments; CLI commands pass
  them from `ctx.obj`. `tests/test_library_boundary.py` enforces it.
- UBL discount math: `LineExtensionAmount` is gross; `AllowanceCharge.Amount` is negative for discounts; taxable = gross − |discount|; VAT is calculated on the taxable amount.
- ANAF message retention window: 60 days.
- Library packages do not import `typer`; display logic lives in `libanaf/cli/`. Exception still to clean up:
  `invoices/process.py` prints through a Rich console (imported locally, so `import libanaf` works without `[cli]`).
- Consumers (cabinet) import only from the top-level `libanaf` (`__all__`, ADR 0003); a name cabinet needs is added there.
- `libanaf/sync_report.py` is the only caller of the failure tracker and the alerts, and holds the `email_to` guard.
- `failure_tracker` never raises: I/O errors are logged as warnings so a broken state file cannot mask the original
  sync failure.
- `TokenExpiredError` means the refresh token is dead: send the alert, do not retry.
