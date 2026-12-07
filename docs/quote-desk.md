# Quotations: public snapshot and private desk

The GitHub Pages dashboard is a historical research snapshot. The quote card does not make market-data requests there. GitHub Actions packages only `site/`; it does not publish the private server or account data.

For your own authorized IBKR account, start and sign in to the IBKR Client Portal Gateway on your own computer using IBKR's documented process. You need IBKR API market-data entitlement for the selected symbols. Run these from the full checkout on that computer:

```bash
uv sync --frozen
uv run python -m scripts.quote_desk
```

Open `http://127.0.0.1:8768/`. It serves the display and a read-only same-origin endpoint on loopback. It doesn't log in for you, route orders, upload or persist quotes, call third-party frontend scripts, or fall back to the last trade. Don't serve it through a public tunnel, a remote shared system, or GitHub Pages.

The UI shows IBKR top-of-book snapshots at two-second polling intervals. Its update time comes from the provider's snapshot, not an exchange tick timestamp. A quote older than five seconds, missing either side or size, halted, disconnected, delayed, or outside the covered sessions does not display actionable numbers. Session labels cover 04:00–20:00 Eastern on eligible trading days, with holiday/early-close guards; overnight isn't supported. The bid and ask identify displayed liquidity on the feed, not a guaranteed fill.

Local check without connecting IBKR:

```bash
uv run python -m unittest discover -s tests -p test_quote_desk.py
node tests/quote_card_node.cjs
```

[IBKR snapshot fields](https://www.interactivebrokers.com/docs/web-api/trading/market-data/top-of-book-snapshots) · [IBKR data-use restrictions](https://www.interactivebrokers.com/docs/market-data/faq)
