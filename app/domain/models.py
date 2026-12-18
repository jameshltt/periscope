from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_value(item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class Account:
    id: str
    provider: str
    account_type: str
    currency: str
    external_account_id: str


@dataclass(frozen=True)
class Asset:
    id: str
    name: str
    asset_type: str
    currency: str
    symbol: Optional[str] = None


@dataclass(frozen=True)
class Holding:
    account_id: str
    asset_id: str
    quantity: Decimal
    cost_basis: Decimal
    valuation: Decimal
    valuation_date: date
    allocation_category: Optional[str] = None


@dataclass(frozen=True)
class Transaction:
    # Stable and unique across providers, e.g. "trading212:txn:<reference>".
    # Derived from the provider's own reference so re-syncing yields the same id.
    id: str
    account_id: str
    transaction_type: str
    timestamp: datetime
    amount: Decimal
    currency: str
    asset_id: Optional[str] = None
    quantity: Optional[Decimal] = None


@dataclass(frozen=True)
class Valuation:
    account_id: str
    timestamp: datetime
    value: Decimal
    currency: str
    source: str


@dataclass(frozen=True)
class Document:
    id: str
    provider: str
    statement_date: date
    received_at: datetime
    storage_location: str
    document_hash: str
    parser_version: str
    processing_status: str
    validation_errors: List[str] = field(default_factory=list)


def to_dict(entity: Any) -> Dict[str, Any]:
    return _json_value(asdict(entity))