---
name: invoice-validation-fix
description: Fix a downloaded e-Factura invoice that fails to parse (pydantic validation error in logs/libanaf.log). Use when the user says an imported invoice reports a problem, asks to check the log, or `invoices process`/`show` fails on one XML.
---

# Invoice validation fix

A supplier's XML is valid for ANAF but our UBL model is stricter. Fix the model to match the schema, not the supplier.

1. **Find the failure**: `tail -100 logs/libanaf.log | rg -A8 ERROR`. Note the XML path under `dlds/` and the pydantic
   field path (e.g. `delivery.delivery_party.party_name.name`).
2. **See the element**: `rg -n -B3 -A3 '<cac:DeliveryParty>' dlds/<id>.xml`; confirm what is empty or missing.
3. **Check the rules**. Cardinality and types: the OASIS UBL 2.1 XSDs (`UBL-CommonAggregateComponents-2.1.xsd`,
   `UBL-CommonBasicComponents-2.1.xsd`, `CCTS_CCT_SchemaModule-2.1.xsd` under
   `https://docs.oasis-open.org/ubl/os-UBL-2.1/xsd/common/`); look up `minOccurs` in the parent type and the base type
   (`cbc:Name` → `NameType` → `TextType`, which allows an empty string). Business rules (BR-*, BR-RO-*): the
   Schematron files in `docs/ro16931-ubl-1.0.9.zip` (`unzip -p ... cius-ro/RO16931-rules.sch | rg <Element>`).
   Only relax what both allow; if they forbid it, report that the supplier XML is invalid instead of changing the
   model.
4. **Smallest model change** in `libanaf/ubl/cac.py` (or `invoice.py` / `credit_note.py`): usually `str | None` with
   `default=None`. Do not loosen siblings.
5. **Grep every reader** of the field (`rg -n 'party_name\.name' libanaf`) and make each handle `None`
   (`show.py`, `ubl_document.py`, `summary.py`, `pdf_render.py` are the usual ones).
6. **Test**: copy the minimal failing XML into `tests/fixtures/` (strip personal data), add a parse test, run
   `uv run python -m pytest tests/`. Re-parse the real file:
   `uv run python -c "from libanaf.ubl import parse_ubl_document; print(parse_ubl_document('dlds/<id>.xml'))"`.
7. **Branch and commit**: `fix/<element>`, message `fix(ubl): accept <what> in <Element>`. Rerun
   `uv run libanaf invoices process` to produce the missing PDF. Merge only when the user says so.
