"""Owner-only, read-only IBKR top-of-book snapshots. Never deploy this desk to Pages."""
from __future__ import annotations

import argparse
import json
import math
import ssl
import time
from datetime import datetime, time as clock_time, timedelta, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener
from zoneinfo import ZoneInfo

SYMBOLS = {"TSLA": 76792991, "SPCX": 890493863, "SPY": 756733, "QQQ": 320227571,
           "NVDA": 4815747}
FIELDS = "31,84,85,86,88,6509"
MAX_AGE_MS = 5000
ROOT = Path(__file__).resolve().parents[1]
ET = ZoneInfo("America/New_York")


@lru_cache(maxsize=1)
def _market_calendar():
    import exchange_calendars
    return exchange_calendars.get_calendar("XNYS")


def market_session(now_ms):
    # Deliberately supports 04:00–20:00 ET only; no blanket 23-hour coverage claim.
    local = datetime.fromtimestamp(now_ms / 1000, timezone.utc).astimezone(ET)
    day = local.date().isoformat()
    cal = _market_calendar()
    if not cal.is_session(day):
        return "CLOSED"
    market_open = cal.session_open(day).to_pydatetime().astimezone(ET)
    market_close = cal.session_close(day).to_pydatetime().astimezone(ET)
    if market_open <= local < market_close:
        return "RTH"
    if clock_time(4) <= local.time() and local < market_open:
        return "PRE"
    if market_close <= local < min(market_close + timedelta(hours=4), datetime.combine(local.date(), clock_time(20), ET)):
        return "POST"
    return "CLOSED"


def _positive(value):
    if isinstance(value, bool):
        return None
    try:
        x = float(str(value).replace(",", ""))
    except (ValueError, TypeError):
        return None
    return x if math.isfinite(x) and x > 0 else None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The private adapter never follows the local gateway to another origin.
        return None


class QuoteDesk:
    def __init__(self, gateway, *, clock=lambda: time.time_ns() // 1_000_000,
                 session=market_session, monotonic=time.monotonic):
        self.gateway = gateway
        self.clock = clock
        self.session = session
        self.monotonic = monotonic
        self.lock = Lock()
        self.last_poll = None
        self.last = None
        self.ready = False

    def snapshot(self, symbol):
        seen = self.clock()
        session = self.session(seen)
        base = {"symbol": symbol, "session": session, "source": "IBKR Client Portal",
                "quote_type": "provider_snapshot", "received_at_ms": seen}
        if symbol not in SYMBOLS:
            return {**base, "status": "UNSUPPORTED"}
        if session not in {"PRE", "RTH", "POST"}:
            return {**base, "status": "CLOSED"}
        with self.lock:
            start = self.monotonic()
            if self.last_poll is not None and start - self.last_poll < 0.75:
                if self.last and self.last["symbol"] == symbol and self.last["session"] == session:
                    return self.last
                return {**base, "status": "WAITING"}
            self.last_poll = start
            self.last = self._fetch(symbol, base)
            return self.last

    def _fetch(self, symbol, base):
        try:
            auth = self.gateway.auth_status()
            if not (auth.get("authenticated") and auth.get("connected")) or auth.get("competing"):
                self.ready = False
                return {**base, "status": "DISCONNECTED"}
            if not self.ready:
                self.gateway.ensure_accounts()
                self.ready = True
            rows = self.gateway._request("GET", "/iserver/marketdata/snapshot", {
                "conids": str(SYMBOLS[symbol]), "fields": FIELDS})
        except (OSError, ValueError, RuntimeError, TypeError):
            self.ready = False
            return {**base, "status": "DISCONNECTED"}
        now = self.clock()
        if self.session(now) != base["session"]:
            return {**base, "status": "WAITING"}
        base = {**base, "received_at_ms": now}
        row = next((r for r in rows if isinstance(r, dict) and str(r.get("conid")) == str(SYMBOLS[symbol])), None) if isinstance(rows, list) else None
        if not row:
            return {**base, "status": "MISSING"}
        if str(row.get("31", "")).strip().upper().startswith("H"):
            return {**base, "status": "HALTED"}
        if not str(row.get("6509") or "").startswith("R"):
            return {**base, "status": "DELAYED"}
        bid, ask, bs, az, updated = (_positive(row.get(f)) for f in ("84", "86", "88", "85", "_updated"))
        if not all(v is not None for v in (bid, ask, bs, az, updated)) or bid > ask:
            return {**base, "status": "MISSING"}
        if not (bs.is_integer() and az.is_integer() and updated.is_integer() and updated >= 1_000_000_000_000):
            return {**base, "status": "MISSING"}
        if not 0 <= now - updated <= MAX_AGE_MS:
            return {**base, "provider_updated_ms": int(updated), "status": "STALE"}
        return {**base, "status": "LIVE_SNAPSHOT", "provider_updated_ms": int(updated),
                "bid": bid, "ask": ask, "bid_size": int(bs), "ask_size": int(az)}


PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Quant Detective 私人盘口</title>
<style>
html{color-scheme:dark;background:#151716;color:#f7f7f5;font:15px system-ui}
body{max-width:40rem;margin:8vh auto;padding:0 1.25rem}
h1{letter-spacing:-.04em} p{color:#c8ccc5;line-height:1.5}
label{display:block}select{margin:.4rem 0 1.5rem;padding:.4rem}
[data-quote-card]{background:#202422;padding:1.25rem;border:1px solid #394039;border-radius:.8rem}
dl{display:grid;grid-template-columns:repeat(3,1fr);gap:1rem}
dt{font-size:.8rem;color:#bdc4b8}dd{margin:.35rem 0 0;font-variant-numeric:tabular-nums}
</style>
<h1>私人盘口</h1>
<p>仅本机。价格和股数来自 IBKR 快照，时间为券商更新时刻，不是交易所逐笔时间。</p>
<label for="qd-symbol">标的</label><select id="qd-symbol">{symbols}</select>
<section data-quote-card data-quote-mode="private" aria-label="盘口"></section>
<script src="./quote-card.js" defer></script></html>
"""


class QuoteHandler(BaseHTTPRequestHandler):
    def _headers(self, status, mime, body):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
                         "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _allowed(self):
        allowed = {"127.0.0.1:" + str(self.server.server_port),
                   "localhost:" + str(self.server.server_port)}
        host = self.headers.get_all("Host") or []
        origin = self.headers.get_all("Origin") or []
        return (len(host) == 1 and host[0] in allowed
                and (not origin or origin == ["http://" + host[0]])
                and self.headers.get("Sec-Fetch-Site") in {None, "same-origin", "none"})

    def do_GET(self):
        if not self._allowed():
            self.send_error(403)
            return
        raw = urlsplit(self.path)
        if raw.scheme or raw.netloc or len(self.path) > 128:
            self.send_error(400)
        elif raw.path == "/" and not raw.query:
            values = "".join(f"<option>{s}</option>" for s in SYMBOLS)
            body = PAGE.replace("{symbols}", values).encode()
            self._headers(200, "text/html; charset=utf-8", body)
        elif raw.path == "/quote-card.js" and not raw.query:
            self._headers(200, "text/javascript; charset=utf-8", (ROOT / "site" / "quote-card.js").read_bytes())
        elif raw.path == "/api/quote":
            query = parse_qs(raw.query, keep_blank_values=True)
            if set(query) != {"symbol"} or len(query["symbol"]) != 1 or query["symbol"][0] not in SYMBOLS:
                self.send_error(400)
                return
            value = self.server.desk.snapshot(query["symbol"][0])
            self._headers(200, "application/json; charset=utf-8", json.dumps(value, allow_nan=False).encode())
        else:
            self.send_error(404)

    def do_POST(self):
        self.send_error(405)

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_POST

    def log_message(self, *args):
        # Do not log personalized quote requests.
        pass


def make_server(port, desk):
    app = ThreadingHTTPServer(("127.0.0.1", port), QuoteHandler)
    app.desk = desk
    return app


def main():
    p = argparse.ArgumentParser(description="Local, read-only IBKR snapshot display")
    p.add_argument("--port", type=int, default=8768)
    args = p.parse_args()
    from market_data.ibkr_cpg import ClientPortalGateway
    # IBKR's local gateway uses a self-signed certificate. Disable proxies and refuse redirects.
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl._create_unverified_context()), NoRedirect())
    gateway = ClientPortalGateway(timeout=3, opener=lambda request, timeout, context: opener.open(request, timeout=timeout))
    with make_server(args.port, QuoteDesk(gateway)) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
