import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from http.client import HTTPConnection
from threading import Thread

from scripts.quote_desk import QuoteDesk, make_server, market_session


NOW = 1796644800000
GOOD = {"conid": 76792991, "84": "100.10", "86": "100.14", "88": "300", "85": "200",
        "_updated": NOW - 150, "6509": "RpB", "31": "100.12"}


class FakeGateway:
    def __init__(self, row=None, authenticated=True):
        self.row = row
        self.authenticated = authenticated
        self.calls = []

    def auth_status(self):
        return {"authenticated": self.authenticated, "connected": True, "competing": False}

    def ensure_accounts(self):
        return ["NOT_FOR_DISPLAY"]

    def _request(self, method, path, params):
        self.calls.append((method, path, params))
        return [self.row] if self.row else []


def desk(gateway, session="PRE"):
    return QuoteDesk(gateway, clock=lambda: NOW, session=lambda _: session, monotonic=lambda: 20)


class QuoteDeskTest(unittest.TestCase):
    def test_fresh_pre_market_quote_and_snapshot_timestamp(self):
        gw = FakeGateway(GOOD)
        result = desk(gw).snapshot("TSLA")
        self.assertEqual(result["status"], "LIVE_SNAPSHOT")
        self.assertEqual((result["bid"], result["ask"], result["bid_size"], result["ask_size"]), (100.10, 100.14, 300, 200))
        self.assertEqual(result["provider_updated_ms"], NOW - 150)
        self.assertEqual(result["received_at_ms"], NOW)
        self.assertEqual(result["session"], "PRE")
        self.assertNotIn("event_timestamp", result)
        self.assertEqual(gw.calls[0], ("GET", "/iserver/marketdata/snapshot", {
            "conids": "76792991", "fields": "31,84,85,86,88,6509"}))

    def test_rejects_stale_future_crossed_delayed_missing_and_halted(self):
        variants = [
            ({"_updated": NOW - 5500}, "STALE"),
            ({"_updated": NOW + 1}, "STALE"),
            ({"84": "100.15"}, "MISSING"),
            ({"85": ""}, "MISSING"),
            ({"88": "1.5"}, "MISSING"),
            ({"_updated": None}, "MISSING"),
            ({"6509": "D"}, "DELAYED"),
            ({"6509": "Z"}, "DELAYED"),
            ({"31": "H100.12"}, "HALTED"),
        ]
        for patch, expected in variants:
            with self.subTest(patch=patch):
                result = desk(FakeGateway({**GOOD, **patch})).snapshot("TSLA")
                self.assertEqual(result["status"], expected)
                self.assertNotIn("bid", result)

    def test_closed_and_no_login_fail_without_calling_price_endpoint(self):
        gw = FakeGateway(GOOD, authenticated=False)
        self.assertEqual(desk(gw, "CLOSED").snapshot("TSLA")["status"], "CLOSED")
        self.assertEqual(desk(gw).snapshot("TSLA")["status"], "DISCONNECTED")
        self.assertEqual(gw.calls, [])

    def test_symbol_switch_never_reuses_another_contract_row(self):
        gw = FakeGateway(GOOD)
        timepoints = iter((20, 21))
        d = QuoteDesk(gw, clock=lambda: NOW, session=lambda _: "PRE", monotonic=lambda: next(timepoints))
        self.assertEqual(d.snapshot("TSLA")["status"], "LIVE_SNAPSHOT")
        result = d.snapshot("SPCX")
        self.assertEqual((result["status"], result["symbol"]), ("MISSING", "SPCX"))
        self.assertNotIn("bid", result)
        self.assertEqual(d.snapshot("NOTALLOWED")["status"], "UNSUPPORTED")

    def test_market_session_respects_mock_calendar_and_early_close(self):
        class Stamp:
            def __init__(self, time):
                self.time = datetime.fromisoformat(time).replace(tzinfo=timezone.utc)
            def to_pydatetime(self):
                return self.time
        class Calendar:
            def is_session(self, day):
                return day == "2026-11-27"
            def session_open(self, day):
                return Stamp("2026-11-27T14:30:00")
            def session_close(self, day):
                return Stamp("2026-11-27T18:00:00")
        with patch("scripts.quote_desk._market_calendar", return_value=Calendar()):
            for instant, expected in [
                ("2026-11-27T08:59:00Z", "CLOSED"),
                ("2026-11-27T09:00:00Z", "PRE"),
                ("2026-11-27T14:30:00Z", "RTH"),
                ("2026-11-27T18:00:00Z", "POST"),
                ("2026-11-27T22:00:00Z", "CLOSED"),
                ("2026-11-28T15:00:00Z", "CLOSED"),
            ]:
                with self.subTest(instant=instant):
                    self.assertEqual(market_session(int(datetime.fromisoformat(instant).timestamp() * 1000)), expected)

    def test_private_route_host_origin_and_methods(self):
        server = make_server(0, desk(FakeGateway(GOOD)))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def request(path, method="GET", headers=None):
            conn = HTTPConnection("127.0.0.1", server.server_port)
            try:
                conn.request(method, path, headers=headers or {})
                res = conn.getresponse()
                return res.status, dict(res.getheaders()), res.read()
            finally:
                conn.close()

        try:
            status, headers, content = request("/api/quote?symbol=TSLA")
            self.assertEqual(status, 200)
            self.assertIn(b"LIVE_SNAPSHOT", content)
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertNotIn("Access-Control-Allow-Origin", headers)
            self.assertEqual(request("/api/quote?symbol=TSLA", headers={"Origin": "https://example.com"})[0], 403)
            self.assertEqual(request("/api/quote?symbol=TSLA", headers={"Host": "evil.example"})[0], 403)
            self.assertEqual(request("/api/quote?symbol=TSLA", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
            self.assertEqual(request("/api/quote?symbol=TSLA", method="POST")[0], 405)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
