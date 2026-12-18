# Provider integration research

Researched 2026-12-18. Goal: pull enough data from each provider to show one consolidated view of wealth (balances, holdings, valuations, transactions). Findings come from vendor docs and search results at that date. Items marked **verify** were not confirmed in a primary source and need a check before building.

## Summary

| Provider | Official API for a personal account? | Auth | Data available | Recommended route |
|---|---|---|---|---|
| Trading 212 | Yes, Invest and Stocks ISA only | API key + secret, HTTP Basic | Account, positions, orders, dividends, transactions, CSV export | Direct adapter |
| Kraken | Yes | API key + private key (signed requests) | Balances, trades, ledger entries | Direct adapter, query-only key |
| Luno | Yes | API key + secret, per-key permissions | Wallet balances, transactions, orders | Direct adapter, read-only key |
| Monzo | Yes, but for personal and small private use only | OAuth2, approval in the Monzo app | Accounts, balance, pots, transactions | Direct adapter, single-user |
| Revolut | No for personal accounts | Open Banking needs eIDAS or OBIE certificate | n/a | Aggregator (TrueLayer) or statement ingestion |
| FNB (South Africa) | No public retail API | n/a | n/a | Statement ingestion by email; aggregator (Stitch) only if commercial |
| EasyEquities | No documented API | Unofficial scraping with username and password | Balances, holdings | Statement ingestion; scraping only as a risk-accepted fallback |
| Email statements | Gmail API, Microsoft Graph, IMAP, or forwarding to an inbound address | OAuth2, app password, or a dedicated address | Raw statement PDFs and bodies | Forward-to-S3 inbound address first |

## Direct provider APIs

### Trading 212

- Public API works only for Invest and Stocks ISA accounts, not CFD ([docs](https://docs.trading212.com/api/section/general-information)).
- Keys are created in the app under Settings, then API. Auth is HTTP Basic with the key as username and secret as password. This is confirmed in the [official docs](https://docs.trading212.com/api/section/general-information), which still list a legacy single-key header. Implemented in `app/ingestion/trading212.py`.
- Multi-currency accounts are not supported by the API. All values come back in the primary account currency.
- Covers account, instruments, orders, positions, history and pies. Historical events include orders, dividends and cash transactions, plus downloadable CSV reports ([history API listing](https://apis.apievangelist.com/store/trading212-historical-events-api/)). Paginated endpoints return `items` and `next_page_path`.
- Demo and live hosts exist (`demo.trading212.com`, `live.trading212.com`). Develop against demo.
- All calls are rate limited, with per-function limits ([limits](https://docs.trading212.com/api/section/rate-limiting/function-specific-limits)). Poll on a schedule, not on every page view.
- Maps to: `Account`, `Holding` (quantity, average price, current value), `Transaction` (dividends, deposits, orders).

### Kraken

- Official REST API. Create a key at Settings, then API ([permissions guide](https://docs.kraken.com/exchange/guides/rest/api-keys)).
- For read-only tracking, enable Query Funds, Query Open Orders & Trades, Query Closed Orders & Trades and Query Ledger Entries. Leave deposit, withdraw and order permissions off. A query-only key cannot trade or withdraw ([portfolio tracker guide](https://thecrypto.app/guides/track-kraken)). The balance endpoints need Query Funds ([Kraken support](https://support.kraken.com/vi/articles/360000919966-how-to-create-an-api-key)).
- Private endpoints use a signed request (nonce plus HMAC). Public price endpoints give valuations in fiat.
- Maps to: `Holding` per asset, `Transaction` from ledger entries, `Valuation` from ticker prices.
- Store the private key in Secrets Manager. It is shown once at creation.

### Luno

- Official API with per-key permissions. A read-only permission covers wallet balances, transaction history, orders and receive addresses ([Luno help](https://guide.luno.com/hc/en-gb/articles/24590432698013-How-do-I-create-a-Luno-API-key)).
- Auth is HTTP Basic with key id and secret ([API overview](https://www.luno.com/en/developers/api)). There is a legacy `/api/1/` API and a newer exchange API under `/api/exchange/`.
- Maps to: `Holding` per wallet, `Transaction` per account.
- Note: Luno's key permission screen is the control point. Create a dedicated read-only key for Periscope.

### Monzo

- Developer API with OAuth2. The user approves access in the Monzo app after authenticating by email ([docs](https://docs.monzo.com/)).
- Monzo states the Developer API is not suitable for public applications. It is for your own account or a small set of users you explicitly allow ([aiomonzo notes](https://pypi.org/project/aiomonzo/), [community thread](https://community.monzo.com/t/monzo-oauth-whoops-error-only-developer-account-can-connect/180289)). That fits a personal tool. It does not fit a multi-tenant product.
- Access tokens are short lived, so the adapter must store and use the refresh token ([community answer](https://community.monzo.com/t/help-with-oauth-for-use-in-personal-scripts/99804/4)). Only confidential clients get refresh tokens. **verify**.
- Pot transactions can be read by passing the pot's account id to the transactions endpoint ([community thread](https://community.monzo.com/t/expose-pot-transaction-data-via-public-api-parity-with-main-account-transactions/193089/14)).
- **verify**: Monzo limits history to a short window after strong customer authentication. Check before relying on full history, and backfill from statements.
- For a multi-user product, Monzo's own [Open Banking API](https://docs.monzo.com/open-banking) is for licensed third-party providers only. The practical route is an aggregator.

## Providers without a usable personal API

### Revolut

- No public API for personal accounts. The business API is available on paid business plans ([Revolut](https://www.revolut.com/en-LU/business/business-api/)).
- The Open Banking API is for regulated third-party providers. Registering for production needs a valid eIDAS or OBIE certificate ([who can access](https://developer.revolut.com/docs/guides/build-banking-apps/introduction-to-the-open-banking-api/who-can-access-the-api)). A hobby project will not have one.
- Options: use an aggregator that holds the licence (TrueLayer lists Revolut among its UK banks, see below), or ingest monthly statement exports from the app.

### FNB (South Africa)

- FNB's developer offering is an integration channel for businesses (APIs and host-to-host) ([FNB](https://fnb.co.za/integration-channel/index.html)). No public retail account-information API was found.
- Stitch is the main South African open banking aggregator and supports FNB for pay-by-bank. Its pricing is contact-sales with no free plan ([overview](https://www.itechguides.com/products/stitch-banking-api/)). **verify**: whether Stitch data (not payments) access works for an individual's own accounts. It is aimed at enterprises.
- Practical route: FNB emails or lets you download PDF statements. Use statement ingestion.
- Do not store online banking credentials or screen-scrape.

### EasyEquities

- No documented public API. Community clients scrape the site and call its internal backend using a username and password ([example](https://github.com/Samuel-Sendzul/easy-equities), [write-up](https://betterprogramming.pub/analysing-my-easyequities-portfolio-using-python-and-graphql-b6375ef990ee)).
- Risks: breaks without notice, likely against the terms of service **verify**, and needs the account password stored. This conflicts with the project rule that users, not the app, hold credentials.
- Practical route: statement ingestion. Treat scraping as an optional, off-by-default adapter if you accept those risks for your own account.

## Aggregators (cover several banks with one integration)

- **TrueLayer Data API**: accounts, balances, transactions, regular payments across UK banks. A community MCP project lists Monzo, Starling, HSBC, Barclays, Lloyds, NatWest, Nationwide and Santander as covered ([docs](https://docs.truelayer.com/docs/data-api-basics), [example](https://github.com/pimvanoerle/open-banking-mcp)). Confirm Revolut coverage and personal-use access in the Console's supported providers list. **verify**.
- **GoCardless Bank Account Data (formerly Nordigen)**: closed to new signups since 2025 and expected to stay closed to smaller customers into 2027 ([summary](https://dev.to/johnfrandsen/gocardless-alternatives-for-eu-bank-account-data-in-2026-an-honest-field-guide-468l)). Do not plan on it.
- **Stitch**: South Africa and Nigeria, GraphQL, contact-sales pricing (see FNB above).
- Trade-off: an aggregator adds recurring cost, a third party that sees the data, and a dependency. It is worth it only for banks with no direct route (Revolut, FNB).

## Email statement ingestion

Periscope already centres on parsing statements (Ninety One). Email is the delivery channel that covers every provider above, including those with no API.

| Option | How | Pros | Cons |
|---|---|---|---|
| Forward to an inbound address | User sets a forwarding rule to an address you control. Amazon SES receives it, stores the raw message in S3, and queues it on SQS. | No access to the user's mailbox. Fits the planned S3 and SQS design. One mechanism for every provider. | Needs a verified domain. Forwarding rules must be set up per mailbox. Gmail forwarding needs a one-time confirmation. |
| Gmail API | OAuth2 with a Gmail read scope. | Search by sender and label, fetch attachments. | Mail-reading scopes are restricted. An app that stores that data on a server needs Google verification and an annual CASA security assessment ([Google](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification), [Nylas guide](https://developer.nylas.com/docs/provider-guides/google/google-verification-security-assessment-guide/)). For a single owner using their own OAuth client, **verify** whether unverified testing mode is acceptable (refresh tokens may expire after 7 days). |
| Microsoft Graph | Delegated `Mail.Read` for Outlook.com and Microsoft 365 accounts. | Supports personal and organisation accounts ([Graph mail overview](https://learn.microsoft.com/en-us/graph/api/resources/mail-api-overview?view=graph-rest-1.0)). | Needs an app registration. Multi-tenant setup for other users. |
| IMAP with app password | Standard IMAP over TLS. | Works with most providers, no verification process. | The user hands over an app password. Providers keep restricting this. Conflicts with the credential-handling preference. |

Recommendation: start with the forward-to-inbound-address route. Add Gmail and Graph OAuth only when users should connect a mailbox without setting up forwarding.

Handling rules for any email route:

- Filter by known sender and subject before parsing. Drop everything else.
- Store the raw message in S3 with the `document_hash`. Keep PDFs and `.eml` files out of git (already in `.gitignore`).
- Validate sender authentication (SPF, DKIM, DMARC results) before parsing. Statement emails are a phishing and prompt-injection surface.
- PDF passwords: some banks encrypt statements with an ID number or similar. Keep that secret in Secrets Manager.

## Suggested architecture

1. Define an adapter interface in `app/ingestion/` that returns canonical `Account`, `Holding`, `Transaction` and `Valuation` objects. Each provider is one adapter.
2. Two adapter kinds:
   - **Pull adapters** (Trading 212, Kraken, Luno, Monzo, later TrueLayer): scheduled, call the API, normalise.
   - **Document adapters** (Ninety One, FNB, EasyEquities, Revolut exports): triggered by an email arriving in S3, parse, reconcile.
3. Keep credentials in AWS Secrets Manager. One scoped, read-only key per provider.
4. Persist raw responses and raw documents. Normalise from those, so a parser fix can be replayed.
5. Reuse the `Document` model's `parser_version` and `processing_status` for pull results too, or add an equivalent sync-run record.

## Suggested build order

1. Trading 212 and Kraken. Official, read-only keys, clear data. Proves the pull adapter pattern.
2. Luno. Same pattern.
3. Inbound email to S3 (SES), then the Ninety One parser as the first document adapter.
4. Monzo (personal OAuth).
5. FNB and EasyEquities statement parsers.
6. Revolut via TrueLayer or statement exports, depending on cost and coverage.

## Open questions

- Is Periscope single-user (you) or multi-user? It decides Monzo, Gmail and aggregator choices.
- Which Trading 212 account types do you hold (Invest, ISA, CFD)?
- Which mailbox providers receive your statements (Gmail, Outlook, other)?
- Do FNB and EasyEquities statements arrive as PDF, and are they password protected?
- Is a recurring aggregator cost acceptable for Revolut and FNB?
