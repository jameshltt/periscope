# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project

Periscope is a personal wealth aggregation platform. It normalises provider data (first provider: Ninety One statements) into a source-agnostic financial model and presents portfolio, allocation, net-worth and document views. Phase 1 is local-first. The target is AWS (S3, SQS, DynamoDB); the design is meant to live in `docs/architecture.md`.

## Repository state

The README describes more than is committed. As of commit `23b24da`, only these exist:

- `app/domain/models.py`: frozen dataclasses `Account`, `Asset`, `Holding`, `Transaction`, `Valuation`, `Document`, plus `to_dict()`.
- `app/__init__.py`, `app/domain/__init__.py`, `app/ingestion/__init__.py`: empty package markers.
- `docs/`, `tests/`, `web/`: empty directories locally (git does not track them).

Not yet in the repo, although the README mentions them: the Ninety One parser, reconciliation validation, the dashboard API and in-memory repository, `app.server`, the `web/` dashboard shell, the unit tests and `docs/architecture.md`. Do not assume they exist. Check with `git ls-files` before referencing a module, and do not claim a feature works because the README says so.

## Commands

```powershell
python -m unittest discover -s tests -v   # run tests (stdlib unittest, no pytest)
python -m app.server                      # dev server on http://localhost:8000 (not yet committed)
```

## Conventions

- Python, standard library only. Phase 1 has no third-party runtime dependencies; the dashboard is plain HTML/CSS/JS with no build step. Adding a dependency needs an explicit decision.
- Domain entities are `@dataclass(frozen=True)` with type hints (`typing.Optional`, `List`, `Dict`). Keep new entities immutable.
- Money and quantities are `Decimal`, never `float`. Conversion to `float` happens only at the JSON boundary in `to_dict()` / `_json_value()`.
- Dates and timestamps serialise as ISO 8601 strings.
- The domain model must stay provider-agnostic. Provider-specific parsing belongs under `app/ingestion/`, and it maps into the canonical models.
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
