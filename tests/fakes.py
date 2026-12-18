"""Test doubles shared by adapter tests. No network access."""

import json
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

from app.ingestion.http import HttpResponse


def json_response(payload, status: int = 200, headers: Optional[Dict[str, str]] = None) -> HttpResponse:
    return HttpResponse(status, json.dumps(payload).encode("utf-8"), headers or {})


class FakeTransport:
    """Calls ``handler(method, path, query, headers, form)`` and records each request."""

    def __init__(self, handler: Callable[..., HttpResponse]) -> None:
        self.handler = handler
        self.calls: List[Tuple[str, str, Dict[str, str], Optional[bytes]]] = []

    def request(self, method, url, headers=None, body=None) -> HttpResponse:
        headers = dict(headers or {})
        self.calls.append((method, url, headers, body))
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        form = {k: v[0] for k, v in parse_qs(body.decode("utf-8")).items()} if body else {}
        return self.handler(method, parts.path, query, headers, form)


class FixedClock:
    def __init__(self, moment: datetime = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


class SleepRecorder:
    def __init__(self) -> None:
        self.calls: List[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
