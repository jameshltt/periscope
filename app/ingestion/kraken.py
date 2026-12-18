"""Kraken spot pull adapter.

API reference: https://docs.kraken.com/api/docs/guides/spot-rest-auth

Use a key with query-only permissions: Query Funds and Query Ledger Entries.
Leave deposit, withdraw and order permissions off. Kraken returns no cost
basis, so crypto holdings carry ``cost_basis=0`` and a warning.
"""

import base64
import hashlib
import hmac
import time
from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, List, Mapping, Optional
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
from app.ingestion.http import HttpTransport, UrllibTransport
from app.ingestion.util import from_unix, to_decimal

API_URL = "https://api.kraken.com"
LEDGER_PAGE_SIZE = 50  # Kraken returns at most 50 ledger entries per call

# Kraken's legacy internal codes mapped to common symbols.
ASSET_ALIASES = {
    "XXBT": "BTC", "XBT": "BTC", "XETH": "ETH", "ETH2": "ETH", "XXRP": "XRP",
    "XLTC": "LTC", "XXLM": "XLM", "XXMR": "XMR", "XZEC": "ZEC", "XETC": "ETC",
    "XXDG": "DOGE", "XDG": "DOGE", "XREP": "REP", "XMLN": "MLN",
    "ZGBP": "GBP", "ZUSD": "USD", "ZEUR": "EUR", "ZCAD": "CAD", "ZJPY": "JPY",
    "ZAUD": "AUD", "ZCHF": "CHF",
}
# Symbols Kraken still expects in pair names.
PAIR_CODES = {"BTC": "XBT", "DOGE": "XDG"}
FIAT = {"GBP", "USD", "EUR", "CAD", "JPY", "AUD", "CHF", "ZAR"}

AUTH_ERRORS = ("EAPI:Invalid key", "EAPI:Invalid signature", "EGeneral:Permission denied")
RATE_ERRORS = ("EAPI:Rate limit exceeded", "EGeneral:Too many requests", "EService:Throttled", "EOrder:Rate limit exceeded")


def normalise_asset(code: str) -> str:
    """Map a Kraken balance or ledger code to a common symbol.

    Staking and rewards suffixes (.S, .M, .F, .B) fold into the base asset.
    """
    base = code.split(".", 1)[0]
    return ASSET_ALIASES.get(base, base)


def sign(url_path: str, encoded_body: str, nonce: str, secret_b64: str) -> str:
    """API-Sign = HMAC-SHA512(path + SHA256(nonce + body), b64decode(secret))."""
    digest = hashlib.sha256((nonce + encoded_body).encode("utf-8")).digest()
    mac = hmac.new(base64.b64decode(secret_b64), url_path.encode("utf-8") + digest, hashlib.sha512)
    return base64.b64encode(mac.digest()).decode("ascii")


class KrakenAdapter(PullAdapter):
    provider = "kraken"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        quote_currency: str = "GBP",
        account_label: str = "default",
        transport: Optional[HttpTransport] = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleep: Callable[[float], None] = time.sleep,
        max_retries: int = 5,
        rate_limit_backoff_seconds: float = 6.0,
    ) -> None:
        super().__init__()
        if not api_key or not api_secret:
            raise ValueError("api_key and api_secret are required")
        try:
            base64.b64decode(api_secret, validate=True)
        except (ValueError, TypeError):
            raise ValueError("api_secret must be the base64 private key from Kraken") from None
        self._api_key = api_key
        self._api_secret = api_secret
        self._quote = quote_currency.upper()
        self._label = account_label
        self._transport = transport or UrllibTransport()
        self._clock = clock
        self._sleep = sleep
        self._max_retries = max_retries
        self._backoff = rate_limit_backoff_seconds
        self._last_nonce = 0

    def __repr__(self) -> str:  # never expose credentials
        return f"KrakenAdapter(quote={self._quote!r}, label={self._label!r})"

    # ----------------------------------------------------------------- public

    def fetch(self, since: Optional[datetime] = None) -> SyncResult:
        now = self._clock()
        warnings: List[str] = []
        account = Account(
            id=f"{self.provider}:{self._label}",
            provider=self.provider,
            account_type="crypto_exchange",
            currency=self._quote,
            external_account_id=self._label,
        )

        balances = self._private("/0/private/Balance", {})
        quantities: "OrderedDict[str, Decimal]" = OrderedDict()
        for code, amount in sorted(balances.items()):
            symbol = normalise_asset(code)
            quantities[symbol] = quantities.get(symbol, Decimal(0)) + to_decimal(amount)

        assets: List[Asset] = []
        holdings: List[Holding] = []
        total = Decimal(0)
        missing_cost_basis = False
        prices: Dict[str, Optional[Decimal]] = {}
        for symbol, quantity in quantities.items():
            if quantity == 0:
                continue
            asset = _asset(symbol)
            price = self._price(symbol, prices, warnings)
            value = (quantity * price) if price is not None else Decimal(0)
            total += value
            if symbol == self._quote:
                cost_basis = quantity
            else:
                cost_basis = Decimal(0)
                missing_cost_basis = missing_cost_basis or symbol not in FIAT
            assets.append(asset)
            holdings.append(
                Holding(
                    account_id=account.id,
                    asset_id=asset.id,
                    quantity=quantity,
                    cost_basis=cost_basis,
                    valuation=value,
                    valuation_date=now.date(),
                )
            )
        if missing_cost_basis:
            warnings.append("Kraken does not provide cost basis; crypto holdings have cost_basis=0")

        return SyncResult(
            provider=self.provider,
            accounts=[account],
            assets=assets,
            holdings=holdings,
            transactions=self._ledger(account, since),
            valuations=[
                Valuation(
                    account_id=account.id,
                    timestamp=now,
                    value=total,
                    currency=self._quote,
                    source="kraken:balance+ticker",
                )
            ],
            warnings=warnings,
        )

    # ---------------------------------------------------------------- mapping

    def _ledger(self, account: Account, since: Optional[datetime]) -> List[Transaction]:
        params: Dict[str, Any] = {}
        if since is not None:
            params["start"] = int(since.timestamp())
        transactions: List[Transaction] = []
        offset = 0
        while True:
            result = self._private("/0/private/Ledgers", dict(params, ofs=offset))
            entries = result.get("ledger") or {}
            count = int(result.get("count", 0))
            for ledger_id, entry in entries.items():
                transactions.extend(self._ledger_entry(account, ledger_id, entry))
            offset += len(entries)
            if not entries or offset >= count:
                break
        transactions.sort(key=lambda t: (t.timestamp, t.id))
        return transactions

    def _ledger_entry(self, account: Account, ledger_id: str, entry: Mapping[str, Any]) -> List[Transaction]:
        try:
            symbol = normalise_asset(entry["asset"])
            timestamp = from_unix(entry["time"])
            amount = to_decimal(entry["amount"])
            fee = to_decimal(entry.get("fee", "0"))
            entry_type = str(entry.get("type") or "unknown").lower()
        except (KeyError, TypeError):
            raise ParseError(f"ledger entry {ledger_id} missing fields") from None
        is_cash = symbol in FIAT
        asset_id = None if is_cash else _asset(symbol).id
        rows = [
            Transaction(
                id=f"{self.provider}:ledger:{ledger_id}",
                account_id=account.id,
                transaction_type=entry_type,
                timestamp=timestamp,
                amount=amount,
                currency=symbol,
                asset_id=asset_id,
                quantity=None if is_cash else amount,
            )
        ]
        if fee:
            # Kraken reports the fee separately from amount; record it so balances reconcile.
            rows.append(
                Transaction(
                    id=f"{self.provider}:ledger:{ledger_id}:fee",
                    account_id=account.id,
                    transaction_type="fee",
                    timestamp=timestamp,
                    amount=-fee,
                    currency=symbol,
                    asset_id=asset_id,
                    quantity=None if is_cash else -fee,
                )
            )
        return rows

    def _price(self, symbol: str, cache: Dict[str, Optional[Decimal]], warnings: List[str]) -> Optional[Decimal]:
        if symbol == self._quote:
            return Decimal(1)
        if symbol in cache:
            return cache[symbol]
        pair = PAIR_CODES.get(symbol, symbol) + PAIR_CODES.get(self._quote, self._quote)
        price: Optional[Decimal] = None
        try:
            result = self._public("/0/public/Ticker", {"pair": pair})
            ticker = next(iter(result.values()))
            price = to_decimal(ticker["c"][0])  # c = last trade [price, volume]
        except (ProviderError, StopIteration, KeyError, IndexError, TypeError) as err:
            if isinstance(err, (AuthenticationError, RateLimitError)):
                raise
            warnings.append(f"no {self._quote} price for {symbol} (pair {pair}); valued at 0")
        cache[symbol] = price
        return price

    # ------------------------------------------------------------------- http

    def _nonce(self) -> str:
        candidate = int(self._clock().timestamp() * 1000)
        self._last_nonce = max(candidate, self._last_nonce + 1)
        return str(self._last_nonce)

    def _private(self, path: str, params: Dict[str, Any]) -> Any:
        for attempt in range(self._max_retries + 1):
            nonce = self._nonce()
            body = urlencode([("nonce", nonce)] + sorted(params.items()))
            headers = {
                "API-Key": self._api_key,
                "API-Sign": sign(path, body, nonce, self._api_secret),
                "Content-Type": "application/x-www-form-urlencoded; charset=utf-8",
            }
            response = self._transport.request("POST", API_URL + path, headers, body.encode("utf-8"))
            try:
                return self._handle(response, path)
            except RateLimitError:
                if attempt >= self._max_retries:
                    raise
                self._sleep(self._backoff * (attempt + 1))
        raise AssertionError("unreachable")  # pragma: no cover

    def _public(self, path: str, params: Dict[str, Any]) -> Any:
        response = self._transport.request("GET", f"{API_URL}{path}?{urlencode(params)}")
        return self._handle(response, path)

    def _handle(self, response, path: str) -> Any:
        if response.status == 429:
            raise RateLimitError(f"rate limited on {path}", self._backoff)
        if response.status != 200:
            raise ProviderError(f"Kraken returned HTTP {response.status} for {path}")
        try:
            payload = response.json()
        except ValueError:
            raise ParseError(f"invalid JSON from {path}") from None
        errors = payload.get("error") or []
        if errors:
            message = "; ".join(str(e) for e in errors)
            if any(str(e).startswith(AUTH_ERRORS) for e in errors):
                raise AuthenticationError(f"Kraken rejected the key for {path}: {message}")
            if any(str(e).startswith(RATE_ERRORS) for e in errors):
                raise RateLimitError(f"Kraken rate limit on {path}: {message}", self._backoff)
            raise ProviderError(f"Kraken error on {path}: {message}")
        return payload.get("result") or {}


def _asset(symbol: str) -> Asset:
    if symbol in FIAT:
        return Asset(id=f"cash:{symbol}", name=symbol, asset_type="cash", currency=symbol, symbol=symbol)
    # Provider-agnostic id so the same coin held on Luno and Kraken merges.
    return Asset(id=f"crypto:{symbol}", name=symbol, asset_type="crypto", currency=symbol, symbol=symbol)
