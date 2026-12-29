# Automated Supplier Quotation Comparison System

A local procurement decision-support prototype inspired by my internship experience in the recycling industry and exposure to enterprise business workflows. It automates quotation intake, extracts document fields, retains source evidence, requires human verification, and compares matching offers. No confidential company information or paid APIs are required.

## Features

- Flask + custom HTML/CSS/JavaScript dashboard; SQLite storage.
- PDF and UTF-8 text intake, deterministic metadata and pipe-delimited or explicitly headed, space-aligned line-item extraction.
- OCR option for scanned pages using local Tesseract and PyMuPDF; optional local Ollama metadata suggestions with verbatim source evidence.
- Draft review, original extracted text, manual editing, human approval, and SHA-256 duplicate detection.
- Exact SKU, unit, quantity and currency matching; explicit shipping, tax and discount, no guessed missing amounts.
- Commercial terms, unit-price comparisons, and CSV export.
- Token-protected n8n-compatible intake API. Never issues purchase orders or pays suppliers.

## Architecture

```mermaid
flowchart LR
  A[PDF or text upload] --> C[Extract text and fields]
  B[n8n webhook or email adapter] --> C
  C --> D[(SQLite draft and source evidence)]
  D --> E[Human verification]
  E --> F[Like-for-like comparison]
  F --> G[Dashboard and CSV]
```

## Setup

Python 3.11+ recommended. On Windows, run `setup.bat` once, then `run.bat` (both are in the repository root); they handle the expected local Python 3.13 path. Alternatively run these PowerShell commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000. Click **Load sample quotations**, review each fictional offer, approve it for comparison, then select 2–6 approved offers. All demo suppliers and prices are fictional. The sample dates are fixed, so expired samples are intentionally flagged after the stated validity date.

If Python is not on PATH, use the full installed Python executable to create the environment. On macOS/Linux use `python3 -m venv .venv` and `.venv/bin/python`.

## Extraction format and review

The deterministic parser recognizes labels such as Supplier, Quote number, Quote date, Valid until, Currency, Delivery days, Payment terms, Shipping, Tax and Discount. Dates use ISO YYYY-MM-DD; amounts are non-negative decimals with a dot decimal separator. Line rows use:

```text
SKU | Description | Qty | UOM | Unit Price
BRG-6205 | Sealed bearing | 20 | EA | 36.50
```

Space-aligned tables with the same explicit header order are also recognized when text extraction retains column spacing. Other document layouts may require manual entry. Source text is retained separately from edited data; original binary files are not retained. Always verify against the original attachment. A draft can be saved and edited; approval requires supplier, reference, date, currency, and validated line items. An optional supplier-stated grand total is retained separately and must reconcile exactly with the calculated total when available. Missing tax, shipping, and discount remain unknown, not zero. Mark an explicit zero only when confirmed.

### Optional local OCR

Install Tesseract OCR separately and make its executable available on PATH, then install the optional packages:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt
$env:OCR_ENABLED="1"
.\.venv\Scripts\python.exe app.py
```

OCR is attempted on PDF pages with little extractable text; missing dependencies or extraction failures generate a review note. OCR is not a substitute for source verification.

### Optional local language model

If Ollama is running at 127.0.0.1:11434 and a model is installed, set the model name before launching, for example:

```powershell
$env:OLLAMA_MODEL="llama3.2"
.\.venv\Scripts\python.exe app.py
```

The model only suggests missing metadata; suggestions are accepted into drafts only if their exact value and evidence appear in the extracted text. This does not prove semantic correctness. The deterministic parser handles line items, and approval remains manual. The default does not call any LLM. Live OCR and Ollama functionality require local installations and have not been exercised here.

## n8n and email integration

Set a strong local intake token in the Flask terminal:

```powershell
$env:INTAKE_TOKEN = "replace-with-a-long-random-secret"
.\.venv\Scripts\python.exe app.py
```

Import `n8n/quotation-intake.json`. Replace the placeholder Authorization value with the same bearer token (prefer an n8n Header Auth credential for actual use). Change the API hostname if n8n is containerized; if necessary, configure networking deliberately rather than exposing the unauthenticated dashboard. Use an authenticated webhook and keep this local.

A second importable template, `n8n/email-intake-imap.json`, uses an IMAP Email Trigger, a Code node to convert each PDF/TXT attachment to standard base64, and the same authenticated HTTP request. Configure a dedicated permitted mailbox and IMAP credentials, enable attachment download and resolved format, and set the bearer token. It leaves messages unread; digest-based duplicate detection prevents byte-identical copies. The attachment conversion uses n8n's [binary buffer helper](https://docs.n8n.io/build/code-in-n8n/cookbook/code-node/get-the-binary-data-buffer.md). See the [IMAP node documentation](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.emailimap/). Test with fictional data before activation. The email template is not connected to an account or executed live here.

For a test webhook, send JSON containing filename and content_base64 (standard base64 PDF/TXT bytes), or filename ending in .txt plus source_text. The workflow creates a draft and returns its ID and relative review URL. Duplicate byte-identical files return the existing ID. For Gmail, you can adapt the email workflow's trigger to Gmail and download attachments as binary data before the Code node. Email credentials and live n8n configuration are intentionally not embedded.

## Comparison methodology

- Same exact SKU, unit, quantity and ISO currency are necessary to compare unit prices. Product specifications still require human verification.
- Overall landed totals are comparable only when the full basket and currency match, all three costs are explicitly known, any reported total reconciles, and the quotes are currently valid.
- Stated landed amount = sum(quantity × unit price) + stated shipping + stated tax − stated discount. Calculations use Decimal with unrounded input precision; no inferred tax, FX conversion or invoice rounding.
- Delivery days and payment terms remain separate. The lowest comparable cost is not a procurement recommendation.
- Source evidence, statuses and CSV exports permit review; CSV text cells are protected against common spreadsheet-formula injection.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Tests cover extraction, source evidence, validation, decimal amounts, missing-cost and mismatch handling, expiry, deduplication, approval, comparison, CSV export, token authentication and PDF ingestion (when pypdf is installed). Local verification: 13 passed, including PDF extraction and a PDF-to-review-to-comparison-and-export workflow using pypdf 6.21.4. The IMAP attachment transformation passed a mocked JavaScript smoke test, not a live n8n execution.

## Limitations

- English label-based template extraction, not arbitrary invoice/table understanding. Complex PDFs, non-English documents, ambiguous taxes and scanned forms require verification.
- Local SQLite prototype; no enterprise authentication, multi-user access controls, audit-grade document retention, antivirus scanning, or hardened internet deployment.
- OCR and Ollama are optional, and no live mail credentials or n8n run are included.
- This is a portfolio prototype; review original supplier documents, specifications, and contractual terms before making decisions.
