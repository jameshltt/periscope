# Periscope

Personal wealth aggregation platform. Periscope normalises data from banks, brokers, crypto exchanges and emailed statements into one source-agnostic financial model, so you can see net worth, allocation and holdings in one place.

## Status

Early foundation. What exists today:

- Canonical models in `app/domain/models.py`: `Account`, `Asset`, `Holding`, `Transaction`, `Valuation`, `Document`, plus `to_dict()` for JSON output.
- Provider adapter interface in `app/ingestion/base.py`: `PullAdapter` for provider APIs, `DocumentAdapter` for statements, `SyncResult` for their output, and a shared error hierarchy.
- Unit tests for the adapter interface in `tests/`.
- Provider research in [`docs/provider-research.md`](docs/provider-research.md).

Not built yet: any real provider adapter, statement parsers (Ninety One first), reconciliation, the dashboard API, a web UI and the AWS ingestion pipeline.

## Planned providers

| Provider | Route |
|---|---|
| Trading 212 | Pull adapter (official API) |
| Kraken | Pull adapter (query-only key) |
| Luno | Pull adapter (read-only key) |
| Monzo | Pull adapter (personal OAuth) |
| Revolut | Aggregator or statement exports |
| FNB | Emailed statements |
| EasyEquities | Statements |
| Ninety One | Emailed statements |

Statements arrive by email, via a forwarding rule to an inbound address, and flow through S3 and SQS to a document adapter. Details, trade-offs and open questions are in the [research doc](docs/provider-research.md).

## Run the tests

Requires Python 3.8 or later. There are no third-party dependencies.

```powershell
python -m unittest discover -s tests -v
```

## Repository layout

```
app/domain/      canonical financial models
app/ingestion/   provider adapter interface (and, later, the adapters)
tests/           unittest suites
docs/            research and design notes
AGENTS.md        guidance for AI coding agents
```

## Data and secrets

No financial documents or credentials belong in this repository. `.gitignore` excludes `*.pdf`, `*.eml`, `.env`, `.venv/` and `secrets/`. Test fixtures must be synthetic. Provider credentials are read-only keys held in a secrets store, never in code.
