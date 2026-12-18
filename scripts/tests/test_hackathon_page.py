"""/hackathon/: the December Hackathon's page - its dates, the poll, how it works, the test and
Try the pot, the quick start, the results and the FAQ."""

import html as _html
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "hackathon"))

import gen_leaderboard_data as g  # noqa: E402
import htcpcp as h  # noqa: E402

JS = ROOT / "site" / "root" / g.HACKATHON_JS.lstrip("/")
NODE = shutil.which("node")


def page(rows=None, hk=None):
    """The page, with rows as the saved htcpcp results (none when None), and hackathon.json as
    it is unless hk is given."""
    hk = hk or json.loads(g.HACKATHON.read_text(encoding="utf-8"))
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


    def test_the_dates_are_written_out_from_hackathon_json(self):
        w = g._hk_words({"start": "2026-12-19T00:00:00Z", "deadline": "2026-12-31T18:00:00Z", "results": "2027-01-01"})
        self.assertEqual(w, {"start": "December 19", "dates": "December 19 to 31", "deadline": "December 31 at 18:00 UTC",
                             "deadline_day": "December 31", "deadline_time": "18:00 UTC", "results": "January 1"})
        w = g._hk_words({"start": "2027-01-28T09:00:00Z", "deadline": "2027-02-03T17:30:00Z", "results": "2027-02-04"})
        self.assertEqual((w["dates"], w["deadline_time"]), ("January 28 to February 3", "17:30 UTC"))

    def test_the_page_names_no_date_of_its_own(self):
        # every {{name}} in hackathon.md is one hackathon.json fills in, and the clock counts to its times
        hk = json.loads(g.HACKATHON.read_text(encoding="utf-8"))
        md = g.HACKATHON_MD.read_text(encoding="utf-8")
        names = set(re.findall(r"\{\{(\w+)\}\}", md))
        self.assertTrue(names)
        self.assertLessEqual(names, set(g._hk_words(hk)))
        html = page()
        self.assertNotIn("{{", html)
        self.assertIn('data-start="%s" data-deadline="%s" data-results="0"' % (hk["start"], hk["deadline"]), html)
        self.assertIn('data-results="1"', page([{"framework": "pot", "rps": 1, "p99_latency": "1ms"}]))

    def test_the_dates_read_without_the_script(self):
        # what needs hackathon.js shows only once <head> has set .hk-js; the dates are text anyway
        html = page()
        head = html[:html.index("</head>")]
        self.assertIn('classList.add("hk-js")', head)
        self.assertIn('<script src="%s" defer></script>' % g.HACKATHON_JS, html)
        w = g._hk_words(json.loads(g.HACKATHON.read_text(encoding="utf-8")))
        hero = html[html.index('class="hk-hero"'):html.index('class="hk-clock"')]
        for text in (w["dates"], w["deadline_day"], w["results"]):
            self.assertIn(text, hero)
        schedule = re.search(r'<ol class="hk-phases".*?</ol>', html, re.S).group(0)
        self.assertEqual(re.findall(r'data-ph="(\w+)"', schedule), ["vote", "build", "prs", "final", "results"])

    def test_the_script_is_shipped(self):
        self.assertTrue(JS.is_file())
        # assemble_site.sh copies site/root as it is, so the script is served at /assets/hackathon/
        sh = (ROOT / "scripts" / "assemble_site.sh").read_text(encoding="utf-8")
        self.assertIn('cp -r root/. "$out/"', sh)

    def test_the_language_replaces_the_vote_once_it_is_set(self):
        hk = json.loads(g.HACKATHON.read_text(encoding="utf-8"))
        hk["language"] = ""
        html = page(hk=hk)
        self.assertIn("data-vote", html)
        self.assertIn("&quot;language&quot;: &quot;&lt;the poll&#x27;s language&gt;&quot;", html)
        hk["language"] = "Zig"
        html = page(hk=hk)
        self.assertNotIn("data-vote", html)
        self.assertIn('<p class="hk-lang"><span>Language</span><b>Zig</b>', html)
        self.assertIn('href="%s"' % hk["poll"], html)
        self.assertIn("&quot;language&quot;: &quot;Zig&quot;", html)

    def test_the_quick_starts_meta_json_takes_part(self):
        block = re.search(r'<span class="hk-file">frameworks/my-teapot/meta.json</span><pre><code>(.*?)</code></pre>',
                          page(), re.S).group(1)
        meta = json.loads(_html.unescape(block))
        # what scripts/hackathon/lib.sh's hk_entry and the final run (enabled entries) need
        self.assertEqual(meta["tests"], ["htcpcp"])
        self.assertIs(meta["enabled"], True)
        self.assertEqual(meta["display_name"], "my-teapot")

    def test_without_results_the_page_still_leads_with_them(self):
        html = page([])
        self.assertLess(html.index('id="results"'), html.index('id="how-it-works"'))
        self.assertLess(html.index('id="how-it-works"'), html.index('id="the-test-htcpcp"'))
        self.assertLess(html.index('id="the-test-htcpcp"'), html.index('id="start"'))
        self.assertLess(html.index('id="start"'), html.index('id="faq"'))
        self.assertNotIn("hk-podium", html)
        self.assertIn('href="#start">Be the first', html)

    def test_the_top_three_stand_on_a_podium_ahead_of_everything(self):
        rows = [{"framework": "pot-%d" % i, "rps": 1000 * i, "p99_latency": "1ms"} for i in range(1, 6)]
        html = page(rows)
        podium = re.search(r'<ol class="hk-podium".*?</ol>', html, re.S).group(0)
        self.assertEqual(re.findall(r'class="hk-p-n">(.*?)</span>', podium), ["pot-5", "pot-4", "pot-3"])
        self.assertLess(html.index('id="results"'), html.index('id="how-it-works"'))
        # the bar of section links follows the page's order
        bar = re.search(r'<nav class="hk-jump".*?</nav>', html, re.S).group(0)
        self.assertEqual(re.findall(r'href="#([^"]+)"', bar), ["results", "how-it-works", "the-test-htcpcp", "try", "start", "faq"])

    def test_the_faq_opens_question_by_question(self):
        md = g.HACKATHON_MD.read_text(encoding="utf-8")
        questions = re.findall(r"^### (.+)$", md.split("## FAQ", 1)[1], re.M)
        self.assertGreaterEqual(len(questions), 5)
        summaries = re.findall(r'<details class="hk-q" id="[^"]+"><summary>(.*?)</summary>', page())
        self.assertEqual([_html.unescape(s) for s in summaries], questions)

    def test_the_rules_are_cards_and_the_schemes_chips(self):
        html = page()
        rules = re.search(r'<ul class="hk-rules">(.*?)</ul>', html, re.S).group(1)
        self.assertEqual(re.findall(r"<li><strong>(.*?)</strong>", rules),
                         ["Method", "Content type", "Body", "Target", "The teapot", "Additions", "The coffee", "Safe"])
        self.assertIn("<strong>The coffee</strong> Anything else", rules)
        chips = re.search(r'<ul class="hk-schemes">(.*?)</ul>', html, re.S).group(1)
        self.assertEqual(re.findall(r"<code>(.*?)</code>", chips), h.SCHEMES)


def fields(raw):
    """(method, target, content type, body, Accept-Additions or None) of a request htcpcp.py wrote."""
    head, _, body = raw.decode("utf-8").partition("\r\n\r\n")
    lines = head.split("\r\n")
    method, target, _ = lines[0].split(" ", 2)
    headers = dict(line.split(": ", 1) for line in lines[1:])
    return method, target, headers["Content-Type"], body, headers.get("Accept-Additions")


def run_js(calls):
    """[name, args...] calls of hackathon.js's exports under node: each one's result, "error"
    for one that throws (a constant is returned as it is)."""
    runner = ("const h = require(process.argv[1]);"
              "const calls = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));"
              "process.stdout.write(JSON.stringify(calls.map(([f, ...a]) => {"
              " try { return typeof h[f] === 'function' ? h[f](...a) : h[f]; } catch (e) { return 'error'; } })));")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "calls.json"
        path.write_text(json.dumps(calls), encoding="utf-8")
        out = subprocess.run([NODE, "-e", runner, str(JS), str(path)], capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise AssertionError("node failed: " + out.stderr)
    return json.loads(out.stdout)


def py_answer(target, body, header):
    try:
        return list(h.answer(target, body, header))
    except ValueError:
        return "error"


# Requests the validator never sends, at the edges of the rules: Try the pot answers them as
# htcpcp.py does, refusals included.
EDGES = [
    ("/pot-0", "start", "Cream;q=abc"),                      # the teapot answers before the additions are read
    ("/pot-00", "start", None), ("/pot-007", "start", "Rum"),
    ("/pot-1", "start", ""), ("/pot-1", "start", " , ,"), ("/pot-1", "brew", "Cream"),
    ("/pot-1", "start", "Rum;q=0.5, Cream;q=0.5, Skim;q=0.9, Almond"),
    ("/pot-1", "start", "Cream;Q=0.3, Skim;q = 0.4"), ("/pot-1", "start", "Cream;foo=bar;q=0.2, Skim;level=3"),
    ("/pot-1", "start", "Cream;q=1e-1, Skim;q=+.5"), ("/pot-1", "start", "Cream;q=1_0, Skim;q=2"),
    ("/pot-1", "start", "Cream;q=-1, Skim"), ("/pot-1", "start", "Cream;q=inf, Skim;q=1e400"),
    ("/pot-1", "start", "Cream;q=-0, Rum;q=-0.0"), ("/pot-1", "start", "Cream;q=nan"),
    ("/pot-1", "stop", "Whisky"), ("/pot-1", "stop", "Ketchup"), ("/pot-1", "start", "Sugar;q=0"),
    ("/pot-1", "start", "cream"), ("/pot-1", "start", ";q=0.5"),
    ("/pot-1", "start", "Cream;q="), ("/pot-1", "start", "Cream;q"), ("/pot-1", "start", "Cream;q=0x1"),
    ("/pot-1", "start", "Cream;q=1__0"), ("/pot-1", "start", "Cream,\tSkim;q=0.2\x0b"),
    ("/pot-1", "start", "Cream\x1c, Skim"), ("/pot-1", "start", "Cream\ufeff, Skim"),
    ("coffee://elsewhere/pot-2", "start", None), ("tea://localhost:8080/pot-2", "start", None),
    ("koffie://localhost:8080", "start", None), ("koffie:/localhost/pot-1", "start", None),
    ("/pot-", "start", None), ("/pot-x", "start", None), ("/pots-1", "start", None), ("pot-1", "start", None),
    ("", "start", None), ("/pot-1/", "start", None), ("/pot-\u00b2", "start", None),
]


@unittest.skipUnless(NODE, "node is not installed: Try the pot's answers are not checked")
class TryThePotTests(unittest.TestCase):
    """site/root/assets/hackathon/hackathon.js against scripts/hackathon/htcpcp.py."""

    def test_it_knows_the_rfcs_menu_schemes_and_content_types(self):
        got = run_js([["MENU"], ["ALCOHOL"], ["SCHEMES"], ["CONTENT_TYPES"], ["HOST"]])
        self.assertEqual(got, [h.MENU, sorted(h.ALCOHOL, key=h.MENU.index), h.SCHEMES, h.CONTENT_TYPES, h.HOST])

    def test_it_answers_like_the_validator(self):
        # the validator's own checks, rule by rule and scheme by scheme, then requests drawn as it draws them
        cases = [(f[1], f[3], f[4]) for f in (fields(raw) for _, raw, _ in h.fixed_checks(False))]
        self.assertTrue(all(isinstance(a, str) for _, _, a in cases[:3]))
        rnd = random.Random(2026)
        for _ in range(600):
            raw, _ = h.concrete(rnd, rnd.choice(h.kinds(8)))
            _, target, _, body, header = fields(raw)
            cases.append((target, body, header))
        cases += EDGES
        want = [py_answer(*c) for c in cases]
        got = run_js([["answer"] + list(c) for c in cases])
        self.assertEqual([(c, w, x) for c, w, x in zip(cases, want, got) if w != x], [])
        # the cases reach every answer, and refusals
        self.assertEqual({w[0] for w in want if w != "error"}, {200, 406, 418})
        self.assertEqual({w[1] for w in want if w != "error"}, {None, "no", "if-user-awake"})
        self.assertIn("error", want)
        self.assertIn([200, "if-user-awake", "black"], want)
        self.assertIn([200, "no", "stopped"], want)

    def test_it_writes_requests_like_the_validator(self):
        rnd = random.Random(7)
        cases = [fields(h.concrete(rnd, rnd.choice(h.kinds(8)))[0]) for _ in range(300)]
        self.assertEqual(run_js([["request"] + list(c) for c in cases]), [h.request(*c).decode() for c in cases])

    def test_it_starts_as_the_page_was_written(self):
        # the page carries Try the pot's first answer already, so the script changes nothing on load
        html = page()
        method, target, ctype, body, adds = g._HK_TRY
        want = list(h.answer(target, body, adds))
        req, res, why = run_js([["request", method, target, ctype, body, adds], ["response", want], ["explain", want, adds]])
        self.assertIn('<code id="hkReq">%s</code>' % _html.escape(req.replace("\r\n", "\n")), html)
        self.assertIn('<code id="hkRes">%s</code>' % _html.escape(res.replace("\r\n", "\n")), html)
        self.assertIn('<b id="hkCode" class="hk-status s%d">%d %s</b>' % (want[0], want[0], g._HK_REASONS[want[0]]), html)
        self.assertIn('<p class="hk-why" id="hkWhy" aria-live="polite">%s</p>' % _html.escape(why), html)


if __name__ == "__main__":
    unittest.main()
