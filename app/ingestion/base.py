"""Provider adapter interface.

Every provider is one adapter that maps provider data into the canonical
models in ``app.domain.models``. There are two kinds:

* ``PullAdapter``: calls a provider API on a schedule (Trading 212, Kraken,
  Luno, Monzo, an aggregator).
* ``DocumentAdapter``: parses a statement document that arrived by email or
  upload (Ninety One, FNB, EasyEquities, Revolut exports).

Rules for implementations:

* Adapters never read secrets from the environment or disk themselves.
  Credentials are passed in by the caller (for example from Secrets Manager).
* Adapters never write. They return a ``SyncResult`` and the caller persists.
* Document parsing is deterministic: same bytes in, same result out, with no
  network calls and no dependence on the clock.
* Adapters raise the ``ProviderError`` subclasses below, never provider- or
  HTTP-library-specific exceptions.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

from app.domain.models import Account, Asset, Document, Holding, Transaction, Valuation


class ProviderError(Exception):
    """Base class for adapter failures."""


class AuthenticationError(ProviderError):
    """Credentials were rejected, expired or lack the required permission."""


class RateLimitError(ProviderError):
    """The provider throttled the request."""

    def __init__(self, message: str = "rate limited", retry_after_seconds: Optional[float] = None):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ParseError(ProviderError):
    """A document could not be parsed into the canonical model."""


@dataclass(frozen=True)
class SyncResult:
    """Canonical records produced by one adapter run."""

    provider: str
    accounts: List[Account] = field(default_factory=list)
    assets: List[Asset] = field(default_factory=list)
    holdings: List[Holding] = field(default_factory=list)
    transactions: List[Transaction] = field(default_factory=list)
    valuations: List[Valuation] = field(default_factory=list)
    documents: List[Document] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (
            self.accounts
            or self.assets
            or self.holdings
            or self.transactions
            or self.valuations
            or self.documents
        )


class ProviderAdapter(ABC):
    """Common base. ``provider`` is a stable lowercase id such as ``trading212``."""

    provider: str = ""

    def __init__(self) -> None:
        if not self.provider:
            raise TypeError(f"{type(self).__name__} must set a non-empty 'provider' id")


class PullAdapter(ProviderAdapter):
    """Fetches current state from a provider API."""

    @abstractmethod
    def fetch(self, since: Optional[datetime] = None) -> SyncResult:
        """Return accounts, holdings and valuations as of now.

        ``since`` limits transaction history to records at or after that time.
        ``None`` means as much history as the provider offers.
        """


class DocumentAdapter(ProviderAdapter):
    """Parses a statement document into canonical records."""

    @abstractmethod
    def can_parse(self, filename: str, content: bytes) -> bool:
        """Cheap check that this adapter recognises the document.

        Must not raise on unrelated input. Used to route a document that
        arrived by email to the right adapter.
        """

    @abstractmethod
    def parse(self, filename: str, content: bytes) -> SyncResult:
        """Parse ``content`` or raise ``ParseError``.

        The returned ``SyncResult.documents`` must carry the document hash and
        this adapter's parser version.
        """
