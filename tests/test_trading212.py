import base64
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from app.ingestion.base import AuthenticationError, RateLimitError
from app.ingestion.trading212 import Trading212Adapter
from fakes import FakeTransport, FixedClock, SleepRecorder, json_response

SUMMARY = {
    "id": 12345678,
    "currency": "GBP",
    "totalValue": 1523.37,
    "cash": {"availableToTrade": 23.37, "inPies": 0, "reservedForOrders": 0},
    "investments": {"currentValue": 1500.00, "totalCost": 1200.10, "realizedProfitLoss": 0, "unrealizedProfitLoss": 299.90},
}

POSITIONS = [
    {
        "instrument": {"ticker": "VUSAl_EQ", "isin": "IE00B3XXRP09", "name": "Vanguard S&P 500", "currency": "GBP"},
        "quantity": 12.5,
        "averagePricePaid": 80.0,
        "currentPrice": 90.0,
        "walletImpact": {"currency": "GBP", "totalCost": 1000.10, "currentValue": 1125.00, "unrealizedProfitLoss": 124.90},
    },
    {
        "instrument": {"ticker": "AAPL_US_EQ", "name": "Apple", "currency": "USD"},
        "quantity": 2,
        "walletImpact": {"currency": "GBP", "totalCost": 200.00, "currentValue": 375.00, "unrealizedProfitLoss": 175.00},
    },
]

TXN_PAGE_1 = {
    "items": [
        {"reference": "T-2", "type": "DEPOSIT", "amount": 500.0, "currency": "GBP", "dateTime": "2026-11-02T09:15:00.123Z"},
        {"reference": "T-1", "type": "INTEREST_ON_FREE_CASH", "amount": 0.42, "currency": "GBP", "dateTime": "2026-11-01T00:00:00Z"},
    ],
    "nextPagePath": "/api/v0/equity/history/transactions?limit=50&cursor=abc",
}
TXN_PAGE_2 = {
    "items": [{"reference": "T-0", "type": "WITHDRAW", "amount": -50, "currency": "GBP", "dateTime": "2026-10-15T10:00:00+00:00"}],
    "nextPagePath": None,
}
DIVIDENDS = {
    "items": [
        {"reference": "D-2", "ticker": "VUSAl_EQ", "instrument": POSITIONS[0]["instrument"], "amount": 3.21,
         "currency": "GBP", "quantity": 12.5, "paidOn": "2026-12-01T00:00:00Z", "type": "ORDINARY"},
        {"reference": "D-1", "ticker": "VUSAl_EQ", "instrument": POSITIONS[0]["instrument"], "amount": 2.10,
         "currency": "GBP", "quantity": 10, "paidOn": "2026-06-01T00:00:00Z", "type": "ORDINARY"},
    ],
    "nextPagePath": None,
}


def make_handler(overrides=None):
    routes = {
        "/api/v0/equity/account/summary": lambda q: json_response(SUMMARY),
        "/api/v0/equity/positions": lambda q: json_response(POSITIONS),
        "/api/v0/equity/history/transactions": lambda q: json_response(TXN_PAGE_2 if q.get("cursor") == "abc" else TXN_PAGE_1),
        "/api/v0/equity/history/dividends": lambda q: json_response(DIVIDENDS),
    }
    routes.update(overrides or {})

    def handler(method, path, query, headers, form):
        assert method == "GET"
        return routes[path](query)

    return handler


def make_adapter(transport, sleep=None):
    return Trading212Adapter(
        "key-id", "s3cret", environment="demo", transport=transport,
        clock=FixedClock(), sleep=sleep or SleepRecorder(),
    )


class Trading212Tests(unittest.TestCase):
    def test_sends_basic_auth_to_demo_host(self):
        transport = FakeTransport(make_handler())
        make_adapter(transport).fetch()
        method, url, headers, _ = transport.calls[0]
        self.assertTrue(url.startswith("https://demo.trading212.com/api/v0/"))
        expected = "Basic " + base64.b64encode(b"key-id:s3cret").decode()
        self.assertEqual(headers["Authorization"], expected)

    def test_maps_account_holdings_and_valuation_exactly(self):
        result = make_adapter(FakeTransport(make_handler())).fetch()
        self.assertEqual(result.accounts[0].id, "trading212:12345678")
        self.assertEqual(result.accounts[0].currency, "GBP")
        self.assertEqual(result.valuations[0].value, Decimal("1523.37"))

        by_asset = {h.asset_id: h for h in result.holdings}
        vusa = by_asset["isin:IE00B3XXRP09"]  # ISIN-based id
        self.assertEqual(vusa.quantity, Decimal("12.5"))
        self.assertEqual(vusa.cost_basis, Decimal("1000.10"))
        self.assertEqual(vusa.valuation, Decimal("1125.00"))
        self.assertIn("trading212:AAPL_US_EQ", by_asset)  # no ISIN: ticker fallback
        self.assertEqual({a.currency for a in result.assets}, {"GBP", "USD"})

    def test_follows_pagination_and_maps_transaction_types(self):
        result = make_adapter(FakeTransport(make_handler())).fetch()
        cash = {t.id: t for t in result.transactions if t.transaction_type != "dividend"}
        self.assertEqual(set(cash), {"trading212:txn:T-2", "trading212:txn:T-1", "trading212:txn:T-0"})
        self.assertEqual(cash["trading212:txn:T-0"].transaction_type, "withdrawal")
        self.assertEqual(cash["trading212:txn:T-1"].transaction_type, "interest")
        self.assertEqual(cash["trading212:txn:T-2"].amount, Decimal("500.0"))
        self.assertEqual(cash["trading212:txn:T-2"].timestamp, datetime(2026, 11, 2, 9, 15, 0, 123000, tzinfo=timezone.utc))

    def test_since_is_sent_for_transactions_and_filters_dividends(self):
        transport = FakeTransport(make_handler())
        since = datetime(2026, 11, 1, tzinfo=timezone.utc)
        result = make_adapter(transport).fetch(since=since)
        first_txn_call = next(url for _, url, _, _ in transport.calls if "history/transactions" in url)
        self.assertIn("time=2026-11-01T00%3A00%3A00Z", first_txn_call)
        dividends = [t for t in result.transactions if t.transaction_type == "dividend"]
        self.assertEqual([t.id for t in dividends], ["trading212:div:D-2"])
        self.assertEqual(dividends[0].asset_id, "isin:IE00B3XXRP09")

    def test_transaction_ids_are_stable_across_syncs(self):
        first = make_adapter(FakeTransport(make_handler())).fetch()
        second = make_adapter(FakeTransport(make_handler())).fetch()
        self.assertEqual([t.id for t in first.transactions], [t.id for t in second.transactions])
        self.assertEqual(len({t.id for t in first.transactions}), len(first.transactions))

    def test_bad_key_raises_authentication_error(self):
        handler = make_handler({"/api/v0/equity/account/summary": lambda q: json_response({}, status=401)})
        with self.assertRaises(AuthenticationError):
            make_adapter(FakeTransport(handler)).fetch()

    def test_retries_after_rate_limit_then_succeeds(self):
        state = {"calls": 0}
        reset = str(int(FixedClock()().timestamp()) + 4)

        def summary(q):
            state["calls"] += 1
            if state["calls"] == 1:
                return json_response({}, status=429, headers={"x-ratelimit-reset": reset})
            return json_response(SUMMARY)

        sleep = SleepRecorder()
        result = make_adapter(FakeTransport(make_handler({"/api/v0/equity/account/summary": summary})), sleep).fetch()
        self.assertEqual(sleep.calls, [4.0])
        self.assertEqual(result.valuations[0].value, Decimal("1523.37"))

    def test_gives_up_after_max_retries(self):
        handler = make_handler({"/api/v0/equity/account/summary": lambda q: json_response({}, status=429)})
        sleep = SleepRecorder()
        with self.assertRaises(RateLimitError):
            make_adapter(FakeTransport(handler), sleep).fetch()
        self.assertEqual(len(sleep.calls), 3)

    def test_repr_hides_credentials(self):
        adapter = make_adapter(FakeTransport(make_handler()))
        self.assertNotIn("s3cret", repr(adapter))
        self.assertNotIn("key-id", repr(adapter))

    def test_rejects_unknown_environment(self):
        with self.assertRaises(ValueError):
            Trading212Adapter("k", "s", environment="prod")


if __name__ == "__main__":
    unittest.main()
