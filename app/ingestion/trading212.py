"""Trading 212 pull adapter.

API reference: https://docs.trading212.com/ (v0, beta). Only Invest and Stocks
ISA accounts are supported by the API. All values are in the account's primary
currency.

Key permissions needed (read-only): account, portfolio, history:dividends,
history:transactions. Do not enable order permissions for Periscope.
"""

import base64
import hashlib
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Iterator, List, Optional
from urllib.parse import urlencode

from app.domain.models import Account, Asset, Holding, Transaction, Valuation
from app.ingestion.base import (
    AuthenticationError,
    ParseError,
    ProviderError,
    PullAdapter,
    RateLimitError,
    SyncResult,
)
from app.ingestion.http import HttpResponse, HttpTransport, UrllibTransport
from app.ingestion.util import parse_iso_datetime, to_decimal

BASE_URLS = {
    "live": "https://live.trading212.com",
    "demo": "https://demo.trading212.com",
}

PAGE_LIMIT = 50  # API maximum

TRANSACTION_TYPES = {
    "DEPOSIT": "deposit",
    "WITHDRAW": "withdrawal",
    "FEE": "fee",
    "TRANSFER": "transfer",
    "INTEREST_ON_FREE_CASH": "interest",
    "LENDING_INTEREST": "interest",
}


class Trading212Adapter(PullAdapter):
    provider = "trading212"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        environment: str = "live",
        account_type: str = "invest",
        transport: Optional[HttpTransport] = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        super().__init__()
        if environment not in BASE_URLS:
            raise ValueError(f"environment must be one of {sorted(BASE_URLS)}")
        if not api_key or not api_secret:
            raise ValueError("api_key and api_secret are required")
        token = base64.b64encode(f"{api_key}:{api_secret}".encode("utf-8")).decode("ascii")
        self._auth_header = f"Basic {token}"
        self._base_url = BASE_URLS[environment]
        self._account_type = account_type
        self._transport = transport or UrllibTransport()
        self._clock = clock
        self._sleep = sleep
        self._max_retries = max_retries

    def __repr__(self) -> str:  # never expose credentials
        return f"Trading212Adapter(base_url={self._base_url!r})"

    # ----------------------------------------------------------------- public

    def fetch(self, since: Optional[datetime] = None) -> SyncResult:
        now = self._clock()
        summary = self._get("/api/v0/equity/account/summary")
        account = self._account(summary)

        assets: Dict[str, Asset] = {}
        holdings: List[Holding] = []
        for position in self._get("/api/v0/equity/positions"):
            asset, holding = self._position(position, account, now)
            assets[asset.id] = asset
            holdings.append(holding)

        transactions = list(self._cash_transactions(account, since))
        transactions.extend(self._dividends(account, since, assets))

        valuation = Valuation(
            account_id=account.id,
            timestamp=now,
            value=to_decimal(summary["totalValue"]),
            currency=account.currency,
            source="trading212:account_summary",
        )
        return SyncResult(
            provider=self.provider,
            accounts=[account],
            assets=list(assets.values()),
            holdings=holdings,
            transactions=transactions,
            valuations=[valuation],
        )

    # ---------------------------------------------------------------- mapping

    def _account(self, summary: Dict[str, Any]) -> Account:
        try:
            external_id = str(summary["id"])
            currency = summary["currency"]
        except (KeyError, TypeError):
            raise ParseError("account summary missing id or currency") from None
        return Account(
            id=f"{self.provider}:{external_id}",
            provider=self.provider,
            account_type=self._account_type,
            currency=currency,
            external_account_id=external_id,
        )

    def _position(self, position: Dict[str, Any], account: Account, now: datetime):
        try:
            instrument = position["instrument"]
            impact = position["walletImpact"]
            asset = Asset(
                id=_asset_id(instrument),
                name=instrument.get("name") or instrument["ticker"],
                asset_type="equity",
                currency=instrument["currency"],
                symbol=instrument["ticker"],
            )
            holding = Holding(
                account_id=account.id,
                asset_id=asset.id,
                quantity=to_decimal(position["quantity"]),
                cost_basis=to_decimal(impact["totalCost"]),
                valuation=to_decimal(impact["currentValue"]),
                valuation_date=now.date(),
            )
        except (KeyError, TypeError):
            raise ParseError("position missing required fields") from None
        return asset, holding

    def _cash_transactions(self, account: Account, since: Optional[datetime]) -> Iterator[Transaction]:
        params = {"limit": PAGE_LIMIT}
        if since is not None:
            params["time"] = since.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        for item in self._paginate("/api/v0/equity/history/transactions", params):
            raw_type = str(item.get("type", "")).upper()
            reference = item.get("reference") or _fallback_ref(item)
            yield Transaction(
                id=f"{self.provider}:txn:{reference}",
                account_id=account.id,
                transaction_type=TRANSACTION_TYPES.get(raw_type, raw_type.lower() or "unknown"),
                timestamp=parse_iso_datetime(item["dateTime"]),
                amount=to_decimal(item["amount"]),
                currency=item.get("currency") or account.currency,
            )

    def _dividends(
        self, account: Account, since: Optional[datetime], assets: Dict[str, Asset]
    ) -> Iterator[Transaction]:
        for item in self._paginate("/api/v0/equity/history/dividends", {"limit": PAGE_LIMIT}):
            paid_on = parse_iso_datetime(item["paidOn"])
            if since is not None and paid_on < since:
                continue  # endpoint has no time filter, so filter here
            instrument = item.get("instrument") or {"ticker": item.get("ticker")}
            reference = item.get("reference") or _fallback_ref(item)
            yield Transaction(
                id=f"{self.provider}:div:{reference}",
                account_id=account.id,
                transaction_type="dividend",
                timestamp=paid_on,
                amount=to_decimal(item["amount"]),
                currency=item.get("currency") or account.currency,
                asset_id=_asset_id(instrument) if instrument.get("ticker") or instrument.get("isin") else None,
                quantity=to_decimal(item["quantity"]) if item.get("quantity") is not None else None,
            )

    # ------------------------------------------------------------------- http

    def _paginate(self, path: str, params: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
        next_path: Optional[str] = f"{path}?{urlencode(params)}"
        seen = set()
        while next_path:
            if next_path in seen:
                raise ProviderError(f"pagination loop at {next_path}")
            seen.add(next_path)
            page = self._get(next_path)
            for item in page.get("items") or []:
                yield item
            next_path = page.get("nextPagePath")

    def _get(self, path_and_query: str) -> Any:
        url = self._base_url + path_and_query
        for attempt in range(self._max_retries + 1):
            response = self._transport.request("GET", url, {"Authorization": self._auth_header})
            if response.status == 429 and attempt < self._max_retries:
                self._sleep(self._retry_after(response))
                continue
            return self._handle(response, path_and_query)
        raise AssertionError("unreachable")  # pragma: no cover

    def _retry_after(self, response: HttpResponse) -> float:
        reset = response.header("x-ratelimit-reset")
        if reset:
            try:
                return max(1.0, float(reset) - self._clock().timestamp())
            except ValueError:
                pass
        return 5.0

    def _handle(self, response: HttpResponse, path: str) -> Any:
        if response.status == 200:
            try:
                return response.json()
            except ValueError:
                raise ParseError(f"invalid JSON from {path}") from None
        if response.status in (401, 403):
            raise AuthenticationError(
                f"Trading 212 rejected the key for {path} (HTTP {response.status}); "
                "check the key, secret and its permissions"
            )
        if response.status == 429:
            raise RateLimitError(f"rate limited on {path}", self._retry_after(response))
        raise ProviderError(f"Trading 212 returned HTTP {response.status} for {path}")


def _asset_id(instrument: Dict[str, Any]) -> str:
    # ISIN-based ids let the same security held at two providers merge.
    isin = instrument.get("isin")
    if isin:
        return f"isin:{isin}"
    return f"trading212:{instrument['ticker']}"


def _fallback_ref(item: Dict[str, Any]) -> str:
    material = "|".join(f"{key}={item[key]}" for key in sorted(item) if key != "instrument")
    return "h" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]
