# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project

Periscope is a personal wealth aggregation platform. It normalises provider data (banks, brokers, crypto exchanges, emailed statements) into a source-agnostic financial model and presents portfolio, allocation, net-worth and document views. Phase 1 is local-first. The target is AWS (S3, SES, SQS, DynamoDB, Secrets Manager). Provider research and the planned build order are in `docs/provider-research.md`.

## Repository state

Check `git ls-files` before referencing a module. Currently present:

- `app/domain/models.py`: frozen dataclasses `Account`, `Asset`, `Holding`, `Transaction`, `Valuation`, `Document`, plus `to_dict()`.
- `app/ingestion/base.py`: adapter interface. `PullAdapter` (provider APIs), `DocumentAdapter` (statements), `SyncResult`, and the errors `ProviderError`, `AuthenticationError`, `RateLimitError`, `ParseError`.
- `app/ingestion/http.py`: `HttpTransport` protocol and `UrllibTransport` (https only, JSON decimals parsed as `Decimal`).
- `app/ingestion/util.py`: `to_decimal`, `parse_iso_datetime`, `from_unix`.
- `app/ingestion/trading212.py`, `app/ingestion/kraken.py`: pull adapters.
- `tests/`: unit tests. `tests/fakes.py` has `FakeTransport`, `FixedClock` and `SleepRecorder`. Tests never hit the network.
- `docs/provider-research.md`: provider and email-ingestion research.

Not built yet: other adapters, statement parsers, reconciliation, persistence, a scheduler, the dashboard API, a web UI and the AWS pipeline. There is no `app.server` and no `docs/architecture.md`.

## Commands

```powershell
python -m unittest discover -s tests -v   # run tests (stdlib unittest, no pytest)
```

## Conventions

- Python, standard library only. Phase 1 has no third-party runtime dependencies; the dashboard is plain HTML/CSS/JS with no build step. Adding a dependency needs an explicit decision.
- Domain entities are `@dataclass(frozen=True)` with type hints (`typing.Optional`, `List`, `Dict`). Keep new entities immutable.
- Money and quantities are `Decimal`, never `float`. Conversion to `float` happens only at the JSON boundary in `to_dict()` / `_json_value()`.
- Dates and timestamps serialise as ISO 8601 strings.
- `Transaction.id` must be stable and unique, built from the provider's own reference (`<provider>:<kind>:<ref>`), so re-syncing never duplicates rows. Asset ids are provider-agnostic where possible (`isin:<ISIN>`, `crypto:<SYMBOL>`, `cash:<CCY>`) so the same asset merges across providers.
- Adapters take `transport`, `clock` and `sleep` as constructor arguments. Tests inject fakes, so they need no network and no real waiting.
- The domain model must stay provider-agnostic. Each provider is one adapter under `app/ingestion/` that subclasses `PullAdapter` or `DocumentAdapter` and returns a `SyncResult`. Adapters receive credentials from the caller, never read secrets themselves, never write, and raise only `ProviderError` subclasses.
- Parsing and reconciliation must be deterministic: the same input gives the same output, with no network calls or clock dependence. Record `parser_version` and `document_hash` on every `Document`.
- Tests use `unittest` and live in `tests/`. Add tests alongside parser, reconciliation and API changes, using synthetic fixtures.

## Security and data handling

- Never commit financial documents, statements, credentials or secrets. `.gitignore` already excludes `*.pdf`, `*.eml`, `.env`, `.venv/` and `secrets/`. Do not weaken it.
- Test fixtures must be synthetic or fully anonymised. Do not copy real account numbers, names or balances into code, tests, docs or commit messages.
- Do not read or print the user's real statements or AWS credentials. Read AWS access via the standard CLI profile only when a task requires it.
- The API is read-only in Phase 1. Authenticated ingestion comes before any write path.

## Working agreements

- Keep changes small and scoped to the request. No unrequested refactors.
- `.gitattributes` sets `* text=auto`; do not fight line-ending normalisation.
- Commit messages follow the existing style: `feat: ...`, `fix: ...`, `docs: ...`.
- Commit only when asked. Push feature branches, not `main`, unless told otherwise.
