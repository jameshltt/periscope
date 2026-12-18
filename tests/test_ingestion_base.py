import unittest
from datetime import date, datetime
from decimal import Decimal

from app.domain.models import Account, Asset, Holding
from app.ingestion.base import (
    DocumentAdapter,
    ParseError,
    PullAdapter,
    RateLimitError,
    SyncResult,
)


class FakePull(PullAdapter):
    provider = "fake"

    def fetch(self, since=None):
        return SyncResult(
            provider=self.provider,
            accounts=[Account("a1", "fake", "invest", "GBP", "ext-1")],
            assets=[Asset("s1", "Example Fund", "fund", "GBP")],
            holdings=[Holding("a1", "s1", Decimal("2"), Decimal("10"), Decimal("12"), date(2026, 1, 1))],
        )


class FakeDocument(DocumentAdapter):
    provider = "fakedoc"

    def can_parse(self, filename, content):
        return content.startswith(b"FAKE")

    def parse(self, filename, content):
        if not self.can_parse(filename, content):
            raise ParseError("not a fake statement")
        return SyncResult(provider=self.provider)


class AdapterInterfaceTests(unittest.TestCase):
    def test_abstract_base_classes_cannot_be_instantiated(self):
        with self.assertRaises(TypeError):
            PullAdapter()
        with self.assertRaises(TypeError):
            DocumentAdapter()

    def test_adapter_without_provider_id_is_rejected(self):
        class NoId(PullAdapter):
            def fetch(self, since=None):
                return SyncResult(provider="")

        with self.assertRaises(TypeError):
            NoId()

    def test_pull_adapter_returns_canonical_records(self):
        result = FakePull().fetch(since=datetime(2026, 1, 1))
        self.assertEqual(result.provider, "fake")
        self.assertEqual(len(result.accounts), 1)
        self.assertEqual(result.holdings[0].valuation, Decimal("12"))
        self.assertFalse(result.is_empty())

    def test_document_adapter_routes_and_rejects(self):
        adapter = FakeDocument()
        self.assertTrue(adapter.can_parse("s.pdf", b"FAKE statement"))
        self.assertFalse(adapter.can_parse("s.pdf", b"other"))
        self.assertTrue(adapter.parse("s.pdf", b"FAKE statement").is_empty())
        with self.assertRaises(ParseError):
            adapter.parse("s.pdf", b"other")

    def test_sync_result_defaults_are_independent(self):
        first, second = SyncResult(provider="a"), SyncResult(provider="b")
        self.assertIsNot(first.accounts, second.accounts)
        self.assertTrue(first.is_empty())

    def test_rate_limit_error_carries_retry_hint(self):
        error = RateLimitError(retry_after_seconds=30)
        self.assertEqual(error.retry_after_seconds, 30)


if __name__ == "__main__":
    unittest.main()
