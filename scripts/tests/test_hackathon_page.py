"""/hackathon/: the December Hackathon's page - its table, the poll, how it works."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import gen_leaderboard_data as g  # noqa: E402


def page(rows=None):
    """The page, with rows as the saved htcpcp results (none when None)."""
    hk = json.loads(g.HACKATHON.read_text(encoding="utf-8"))
    about = g._static_links(g._doc_html(g.HACKATHON_MD.read_text(encoding="utf-8"), "", "hackathon", g._doc_ids()))
    saved = g.RESULTS
    g.RESULTS = {"htcpcp-4096": rows or [], "baseline-4096": [{"framework": "actix", "rps": 9}]}
    try:
        return g._hackathon_page(hk, about)
    finally:
        g.RESULTS = saved


class HackathonPageTests(unittest.TestCase):
    def test_the_page_links_the_poll_and_says_how_it_works(self):
        html = page()
        hk = json.loads(g.HACKATHON.read_text(encoding="utf-8"))
        self.assertIn('href="%s"' % hk["poll"], html)
        self.assertIn('<link rel="canonical" href="https://http-arena.com/hackathon/">', html)
        self.assertIn(">How it works</h2>", html)
        self.assertIn(">The test: HTCPCP</h2>", html)

    def test_its_links_to_the_knowledge_base_resolve(self):
        # an internal link that does not resolve is printed as plain text
        html = page()
        self.assertIn('href="/docs/add-framework/implementation-rules/all-entries/"', html)
        self.assertNotIn('href="#doc=', html)

    def test_an_empty_table_says_so(self):
        html = page([])
        self.assertIn('class="hk-empty"', html)

    def test_the_saved_results_are_ranked_by_requests_per_second(self):
        html = page([
            {"framework": "slow-pot", "rps": 1000, "p99_latency": "9.1ms"},
            {"framework": "fast-pot", "rps": 2500000, "p99_latency": "0.8ms"},
        ])
        rows = re.findall(r"<tr><td class=\"n\">(\d+)</td><td>(.*?)</td>", html)
        self.assertEqual([(n, re.sub(r"<[^>]+>", "", e)) for n, e in rows],
                         [("1", "fast-pot"), ("2", "slow-pot")])
        self.assertIn("2,500,000", html)
        self.assertNotIn('class="hk-empty"', html)
        # another profile's results are not the hackathon's
        self.assertNotIn(">actix<", html)

    def test_the_coffee_schemes_are_the_rfcs_twenty_three(self):
        md = g.HACKATHON_MD.read_text(encoding="utf-8")
        block = re.search(r"```text\n(.*?)```", md, re.S).group(1).split()
        self.assertEqual(len(block), 23)
        self.assertEqual(len(set(block)), 23)
        self.assertIn("%4Baffee", block)
        self.assertIn("caf%C3%E8", block)

    def test_the_banner_tops_the_page_and_is_its_social_card(self):
        html = page()
        assets = ROOT / "site" / "root"
        for path in (g.HACKATHON_BANNER, g.HACKATHON_BANNER_CARD, "/assets/hackathon/banner-rail.webp"):
            self.assertTrue((assets / path.lstrip("/")).is_file(), path)
        body = html[html.index("<article"):]
        self.assertLess(body.index('class="hk-banner" src="%s"' % g.HACKATHON_BANNER), body.index("<h1"))
        self.assertIn('<meta property="og:image" content="https://http-arena.com%s">' % g.HACKATHON_BANNER_CARD, html)

    def test_the_site_ships_the_page(self):
        sh = (ROOT / "scripts" / "assemble_site.sh").read_text(encoding="utf-8")
        self.assertIn('cp -r generated/hackathon "$out/hackathon"', sh)
        board = (ROOT / "site" / "leaderboard" / "index.html").read_text(encoding="utf-8")
        self.assertIn("href:'/hackathon/'", board)
        # on top of the rail, open and collapsed: the card comes right before the composites
        for mode in ("true", "false"):
            self.assertIn("+ hackCard(%s)\n        + '<div class=\"rail-sec\"><div class=\"rail-h\">Composite</div>'" % mode, board)


if __name__ == "__main__":
    unittest.main()
