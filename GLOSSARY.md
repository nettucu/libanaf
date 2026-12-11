# libanaf

Client for the Romanian tax authority's electronic services: downloading supplier e-Factura documents and reading
the SPV inbox for one Company's certificate.

Implementation notes (modules, classes, storage, data flows) live in [`docs/architecture.md`](./docs/architecture.md),
not here.

## Language

### Authorities and services

**ANAF**:
Agenția Națională de Administrare Fiscală, the Romanian tax authority. Operates both e-Factura and SPV.

**e-Factura**:
ANAF's national electronic invoicing system. libanaf only receives: it lists and downloads Messages, it never uploads.
_Avoid_: SPV (a different service)

**SPV**:
Spațiul Privat Virtual, ANAF's per-taxpayer inbox for tax documents and Requests. Reached through SPVWS2 with a
certificate session imported from a browser, not with the e-Factura OAuth token.
_Avoid_: e-Factura inbox

**CUI / CIF**:
The taxpayer's fiscal identification code. ANAF APIs use the two names interchangeably; code uses `cif` for e-Factura
and SPV message fields and `cui` for SPV request options.

### e-Factura

**Message**:
An entry in the e-Factura message list (`listaMesajeFactura`), identified by a **Message ID**. Each Message points to
one downloadable ZIP that holds the UBL Document and ANAF's signature.
_Avoid_: notification, email

**Message filter**:
The type of Message to list: `E` errors, `T` sent, `P` received, `R` buyer messages (`Filter` enum).

**Retention window**:
ANAF keeps Messages and their ZIPs for 60 days; after that they cannot be listed or downloaded.

**UBL Document**:
A UBL 2.1 XML invoice document conforming to RO-CIUS: either an Invoice or a Credit Note.

**Invoice**:
A UBL Document with root `Invoice`.
_Romanian_: factură

**Credit Note**:
A UBL Document with root `CreditNote`, reversing or reducing an earlier Invoice. Code: `CreditNote`.
_Romanian_: factură de stornare

**RO-CIUS**:
The Romanian Core Invoice Usage Specification: UBL 2.1 / EN 16931 plus national rules. Schemas ship in
`docs/ro16931-ubl-1.0.9.zip`.

**Supplier**:
The `AccountingSupplierParty` of a UBL Document. Its name comes from `PartyName/Name`, falling back to
`PartyLegalEntity/RegistrationName`.
_Romanian_: furnizor

**Line extension amount**:
The gross value of an invoice line (quantity × price), before line discounts.

**Allowance**:
A discount on a line, an `AllowanceCharge` with `ChargeIndicator=false`. Its `Amount` may be negative.
Taxable amount = Line extension amount − |Allowance|; VAT is computed on the taxable amount.
Example (`tests/fixtures/invoice-line-discounts.xml`): 10 × 8.32 = 83.20 gross,
8.32 discount, 74.88 taxable, 15.72 VAT at 21 %, 90.60 total.

**Processing**:
Unzipping downloaded Messages and converting each UBL Document to PDF with ANAF's `xml2pdf` service.
_Avoid_: rendering (that is the local ReportLab PDF, `render-pdf`)

### Authentication

**Access token / Refresh token**:
The e-Factura OAuth2 tokens, stored in the env file. An expired refresh token (`TokenExpiredError`) needs a hard
re-authentication in the browser; it is not retried.

**SPV session**:
Browser cookies for SPVWS2, imported with `spv import-cookies` into `state/spv_cookies.json`. Treat as a password.

### SPV

**SPV message**:
A document in the SPV inbox (answers to Requests, notices, recipise), downloadable as PDF.

**Request**:
A `cerere` filed through SPV for a document (Fisa Rol, declaration duplicates, vector fiscal, ...). The answer arrives
later as an SPV message; every call files a new Request at ANAF.
_Romanian_: cerere / solicitare

### Monitoring

**Sync failure**:
An `invoices download` run that did not get every listed Message: a whole-run failure (network, ANAF) or a partial
one (some Messages failed). Consecutive Sync failures are counted and one email alert fires when the count reaches the
threshold. Token-expired and configuration errors alert immediately and are not counted.

## Relationships

- A **Message** carries exactly one **UBL Document** (in a ZIP).
- A **UBL Document** is an **Invoice** or a **Credit Note**, and has one **Supplier**.
- A **Request** is answered by one **SPV message**.

## Flagged ambiguities

- "Message" means an e-Factura Message unless prefixed with SPV.
- "PDF" means ANAF's `xml2pdf` output (Processing) or the local ReportLab render (`render-pdf`); say which.
