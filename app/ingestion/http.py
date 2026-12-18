"""Minimal HTTP transport for pull adapters (standard library only).

Adapters depend on the ``HttpTransport`` protocol, not on urllib directly, so
tests can pass a fake transport and never touch the network.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, Optional

try:  # Python 3.8+
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    headers: Dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        # Money must never pass through float, so JSON decimals become Decimal.
        return json.loads(self.body.decode("utf-8"), parse_float=Decimal)

    def header(self, name: str) -> Optional[str]:
        lowered = name.lower()
        for key, value in self.headers.items():
            if key.lower() == lowered:
                return value
        return None


class HttpTransport(Protocol):
    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> HttpResponse:
        ...


class UrllibTransport:
    """Real transport. Returns error statuses as responses instead of raising."""

    def __init__(self, timeout_seconds: float = 30.0, user_agent: str = "periscope/0.1") -> None:
        self.timeout_seconds = timeout_seconds
        self.user_agent = user_agent

    def request(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        body: Optional[bytes] = None,
    ) -> HttpResponse:
        if not url.startswith("https://"):
            raise ValueError("only https URLs are allowed")
        all_headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        all_headers.update(headers or {})
        req = urllib.request.Request(url, data=body, headers=all_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                return HttpResponse(resp.status, resp.read(), dict(resp.headers.items()))
        except urllib.error.HTTPError as err:
            return HttpResponse(err.code, err.read() or b"", dict(err.headers.items()))
