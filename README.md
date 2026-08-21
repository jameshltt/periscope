# Periscope

Personal wealth aggregation platform. Periscope normalises provider data into a source-agnostic financial model and presents portfolio, allocation, net-worth, and document views.

## Current status

This repository contains the local-first Phase 1 foundation:

- Canonical account, asset, holding, transaction, valuation, and document models.
- Ninety One statement text parser and deterministic reconciliation validation.
- Read-only dashboard API backed by an in-memory repository for development.
- Dashboard shell using plain HTML/CSS/JavaScript with no external runtime dependencies.
- Unit tests for parsing, reconciliation, and API responses.

The AWS architecture is documented in [`docs/architecture.md`](docs/architecture.md). No financial documents or credentials belong in this repository.

## Run locally

```powershell
python -m unittest discover -s tests -v
python -m app.server
```

Open <http://localhost:8000>.

The demo data is based on the shape of the supplied July 2026 Ninety One statement, not on a production database. The next implementation step is wiring S3/SQS/DynamoDB adapters and authenticated ingestion.
