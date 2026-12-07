"""Verification tests for the static GitHub Pages trading system site (`site/index.html`)."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SITE_HTML = ROOT / "site" / "index.html"
NOJEKYLL = ROOT / "site" / ".nojekyll"


class _IdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for k, v in attrs:
            if k == "id" and v:
                self.ids.append(v)


class PagesSiteVerificationTest(unittest.TestCase):
    def test_site_bundle_and_nojekyll_exist_and_preserve_readonly_invariants(self):
        self.assertTrue(SITE_HTML.is_file(), "site/index.html must exist")
        self.assertTrue(NOJEKYLL.is_file(), "site/.nojekyll must exist")
        html_text = SITE_HTML.read_text(encoding="utf-8")

        for required_token in (
            "QUANT DETECTIVE",
            "辅导模式",
            "Wilder RSI (14)",
            "computeWilderRsiSeries",
            "evaluateCatalysts",
            "signal_ledger.jsonl",
            "PROMOTE_QSL3",
            "VETO_REBUILD",
        ):
            self.assertIn(required_token, html_text)

        self.assertIsNone(re.search(r"\b(?:alert|confirm|prompt)\s*\(", html_text))

    def test_every_dom_id_lookup_has_a_matching_unique_html_element(self):
        html_text = SITE_HTML.read_text(encoding="utf-8")
        collector = _IdCollector()
        collector.feed(html_text)
        seen_ids = set(collector.ids)
        self.assertEqual(len(collector.ids), len(seen_ids), "Duplicate HTML element IDs detected")

        looked_up = set(re.findall(r'getElementById\(\s*["\']([A-Za-z0-9_-]+)["\']\s*\)', html_text))
        missing = sorted(looked_up - seen_ids)
        self.assertEqual(missing, [], f"Missing getElementById targets in site/index.html: {missing}")


if __name__ == "__main__":
    unittest.main()
