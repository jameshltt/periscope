import base64
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from app.ingestion.base import AuthenticationError, RateLimitError
from app.ingestion.kraken import KrakenAdapter, normalise_asset, sign
from fakes import FakeTransport, FixedClock, SleepRecorder, json_response

SECRET = base64.b64encode(b"synthetic-test-secret-not-a-real-key").decode()

BALANCES = {"XXBT": "0.5000000000", "XBT.M": "0.1000000000", "ZGBP": "100.0000", "DOT": "0.0000000000", "FOO": "3"}

LEDGER_PAGES = {
    0: {"count": 3, "ledger": {
        "L-3": {"refid": "R3", "time": 1764590400.5, "type": "trade", "asset": "XXBT", "amount": "0.0100000000", "fee": "0.0000100000"},
        "L-2": {"refid": "R3", "time": 1764590400.5, "type": "trade", "asset": "ZGBP", "amount": "-500.0000", "fee": "0.0000"},
    }},
    2: {"count": 3, "ledger": {
        "L-1": {"refid": "R1", "time": 1764504000, "type": "deposit", "asset": "ZGBP", "amount": "600.0000", "fee": "0.0000"},
    }},
}


def make_handler(overrides=None):
    def balance(form):
        return json_response({"error": [], "result": BALANCES})

    def ledgers(form):
        return json_response({"error": [], "result": LEDGER_PAGES[int(form["ofs"])]})

    def ticker(query):
        if query["pair"] == "XBTGBP":
            return json_response({"error": [], "result": {"XXBTZGBP": {"c": ["50000.0", "0.01"]}}})
        return json_response({"error": ["EQuery:Unknown asset pair"]})

    routes = {"/0/private/Balance": balance, "/0/private/Ledgers": ledgers, "/0/public/Ticker": ticker}
    routes.update(overrides or {})

    def handler(method, path, query, headers, form):
        if path.startswith("/0/private/"):
            assert method == "POST"
            return routes[path](form)
        assert method == "GET"
        return routes[path](query)

    return handler


def make_adapter(transport, sleep=None):
    return KrakenAdapter("pub-key", SECRET, quote_currency="GBP", transport=transport,
                         clock=FixedClock(), sleep=sleep or SleepRecorder())


class SignatureTests(unittest.TestCase):
    def test_matches_kraken_documentation_vector(self):
        # Example from https://docs.kraken.com/api/docs/guides/spot-rest-auth
        secret = "kQH5HW/8p1uGOVjbgWA7FunAmGO8lsSUXNsu3eow76sz84Q18fWxnyRzBHCd3pd5nE9qa99HAZtuZuj6F1huXg=="
        body = "nonce=1616492376594&ordertype=limit&pair=XBTUSD&price=37500&type=buy&volume=1.25"
        self.assertEqual(
            sign("/0/private/AddOrder", body, "1616492376594", secret),
            "4/dpxb3iT4tp/ZCVEwSnEsLxx0bqyhLpdfOpc6fn7OR8+UClSV5n9E6aSS8MPtnRfp32bAb0nmbRn6H8ndwLUQ==",
        )

    def test_normalises_kraken_asset_codes(self):
        self.assertEqual(normalise_asset("XXBT"), "BTC")
        self.assertEqual(normalise_asset("XBT.M"), "BTC")
        self.assertEqual(normalise_asset("ETH2.S"), "ETH")
        self.assertEqual(normalise_asset("ZGBP"), "GBP")
        self.assertEqual(normalise_asset("USD.M"), "USD")
        self.assertEqual(normalise_asset("DOT"), "DOT")


class KrakenAdapterTests(unittest.TestCase):
    def test_private_requests_are_signed_with_increasing_nonces(self):
        transport = FakeTransport(make_handler())
        make_adapter(transport).fetch()
        private = [c for c in transport.calls if "/0/private/" in c[1]]
        nonces = []
        for _, url, headers, body in private:
            path = url[len("https://api.kraken.com"):]
            text = body.decode()
            nonce = text.split("&")[0].split("=")[1]
            nonces.append(int(nonce))
            self.assertEqual(headers["API-Key"], "pub-key")
            self.assertEqual(headers["API-Sign"], sign(path, text, nonce, SECRET))
        self.assertEqual(nonces, sorted(set(nonces)))  # strictly increasing despite a frozen clock

    def test_aggregates_balances_and_values_in_quote_currency(self):
        result = make_adapter(FakeTransport(make_handler())).fetch()
        by_asset = {h.asset_id: h for h in result.holdings}
        self.assertEqual(set(by_asset), {"crypto:BTC", "cash:GBP", "crypto:FOO"})  # zero DOT skipped
        self.assertEqual(by_asset["crypto:BTC"].quantity, Decimal("0.6"))
        self.assertEqual(by_asset["crypto:BTC"].valuation, Decimal("30000.0"))
        self.assertEqual(by_asset["cash:GBP"].valuation, Decimal("100.0000"))
        self.assertEqual(by_asset["cash:GBP"].cost_basis, Decimal("100.0000"))
        self.assertEqual(result.valuations[0].value, Decimal("30100.0"))
        self.assertEqual(result.valuations[0].currency, "GBP")

    def test_unpriced_asset_and_missing_cost_basis_are_warned(self):
        result = make_adapter(FakeTransport(make_handler())).fetch()
        foo = next(h for h in result.holdings if h.asset_id == "crypto:FOO")
        self.assertEqual(foo.valuation, Decimal(0))
        self.assertTrue(any("FOO" in w for w in result.warnings))
        self.assertTrue(any("cost basis" in w for w in result.warnings))

    def test_ledger_pages_fees_and_stable_ids(self):
        transport = FakeTransport(make_handler())
        result = make_adapter(transport).fetch(since=datetime(2025, 12, 1, tzinfo=timezone.utc))
        ledger_forms = [c[3].decode() for c in transport.calls if c[1].endswith("/Ledgers")]
        self.assertEqual(len(ledger_forms), 2)
        self.assertIn("start=1764547200", ledger_forms[0])
        ids = [t.id for t in result.transactions]
        self.assertEqual(ids, ["kraken:ledger:L-1", "kraken:ledger:L-2", "kraken:ledger:L-3", "kraken:ledger:L-3:fee"])
        fee = result.transactions[-1]
        self.assertEqual((fee.transaction_type, fee.amount, fee.currency, fee.asset_id),
                         ("fee", Decimal("-0.0000100000"), "BTC", "crypto:BTC"))
        deposit = result.transactions[0]
        self.assertEqual((deposit.amount, deposit.currency, deposit.asset_id), (Decimal("600.0000"), "GBP", None))

    def test_invalid_key_raises_authentication_error(self):
        handler = make_handler({"/0/private/Balance": lambda f: json_response({"error": ["EAPI:Invalid key"]})})
        with self.assertRaises(AuthenticationError):
            make_adapter(FakeTransport(handler)).fetch()

    def test_rate_limit_backs_off_then_succeeds(self):
        state = {"calls": 0}

        def balance(form):
            state["calls"] += 1
            if state["calls"] == 1:
                return json_response({"error": ["EAPI:Rate limit exceeded"]})
            return json_response({"error": [], "result": {"ZGBP": "1"}})

        sleep = SleepRecorder()
        result = make_adapter(FakeTransport(make_handler({"/0/private/Balance": balance})), sleep).fetch()
        self.assertEqual(sleep.calls, [6.0])
        self.assertEqual(result.valuations[0].value, Decimal("1"))

    def test_persistent_rate_limit_raises(self):
        handler = make_handler({"/0/private/Balance": lambda f: json_response({"error": ["EAPI:Rate limit exceeded"]})})
        with self.assertRaises(RateLimitError):
            make_adapter(FakeTransport(handler)).fetch()

    def test_rejects_non_base64_secret_and_hides_credentials(self):
        with self.assertRaises(ValueError):
            KrakenAdapter("pub", "not base64!!")
        self.assertNotIn(SECRET, repr(make_adapter(FakeTransport(make_handler()))))


if __name__ == "__main__":
    unittest.main()
