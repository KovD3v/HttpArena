"""How the board ranks and shows churn, in both of its copies: the page's script
(churnScore(), churnText() and the popup's churnStepsHtml() in
site/leaderboard/index.html) and the static page gen_leaderboard_data.py writes
for it (_profile_rows(), _churn_score()).

churn ranks on the steps of its plan an entry held, most first, then on the
GET's p99 over the 80% hold, lowest first: churnScore() is that order, the one
the board ranks, sorts and draws its bar on. Its rps is only the last step
held's, so it cannot rank them.
"""
import json
import pathlib
import re
import shutil
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import gen_leaderboard_data as gen  # noqa: E402

# One profile's rows, as the results files keep them, in no order. They rank on
# the steps held, then the GET's p99 at the hold; a tie is a tie.
ROWS = [
    {"fw": "five-a", "churn_steps_held": 5, "churn_steps_total": 19, "churn_get_p99_us": None, "rps": 200000},
    {"fw": "full-slow", "churn_steps_held": 19, "churn_steps_total": 19, "churn_get_p99_us": 52000, "rps": 264000},
    {"fw": "eight", "churn_steps_held": 8, "churn_steps_total": 19, "churn_get_p99_us": 3000, "rps": 235000},
    {"fw": "full-fast", "churn_steps_held": 19, "churn_steps_total": 19, "churn_get_p99_us": 800, "rps": 263000},
    {"fw": "eighteen", "churn_steps_held": 18, "churn_steps_total": 19, "churn_get_p99_us": 1200, "rps": 235500},
    {"fw": "none", "churn_steps_held": 0, "churn_steps_total": 19, "churn_get_p99_us": None, "rps": 0},
]
ORDER = ["full-fast", "full-slow", "eighteen", "eight", "five-a", "none"]
HELD = ["19/19", "19/19", "18/19", "8/19", "5/19", "0/19"]
CELLS = ["19/19 \u00b7 800 \u00b5s", "19/19 \u00b7 52.0 ms", "18/19 \u00b7 1.2 ms", "8/19 \u00b7 3.0 ms", "5/19", "0/19"]
PARTS = [["19/19", "800 \u00b5s"], ["19/19", "52.0 ms"], ["18/19", "1.2 ms"], ["8/19", "3.0 ms"], ["5/19", ""], ["0/19", ""]]

STEPS = [
    {"step": 1, "rate": 636, "pass": True, "fail": None, "rps": 29447, "tpl_p99_us": [510, 900, 3100, 14000],
     "connect_p99_us": 80, "reconnects": 0, "cpu_pct": 640.2, "busiest_pct": 31.0},
    {"step": 2, "rate": 1589, "pass": False, "fail": "p99", "rps": 73571,
     "tpl_p99_us": [2_000_000, 2_100_000, 2_200_000, 2_300_000], "connect_p99_us": 90, "reconnects": 12,
     "cpu_pct": 1600.0, "busiest_pct": 100.0},
    {"step": 2, "rate": 1589, "pass": True, "fail": None, "rps": 73600, "tpl_p99_us": [900, 1500, 4000, 16000],
     "connect_p99_us": None, "reconnects": 0, "cpu_pct": 1610.0, "busiest_pct": None},
]


def page_functions(*names):
    """Each function, whole, as the page's script has it: from its line to the brace that closes it."""
    src = (ROOT / "site/leaderboard/index.html").read_text(encoding="utf-8")
    body = src.index("function lbBoot")
    out = []
    for name in names:
        start = re.search(r"^\s*function %s\(" % name, src[body:], re.M).start() + body
        depth, i = 0, src.index("{", start)
        while True:
            depth += {"{": 1, "}": -1}.get(src[i], 0)
            if depth == 0:
                break
            i += 1
        out.append(src[start:i + 1])
    return "\n".join(out)


def node(script):
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


class BoardChurnTests(unittest.TestCase):
    def test_the_static_page_ranks_on_the_steps_held_then_the_hold_p99(self):
        meta = {r["fw"]: {"type": "flagship"} for r in ROWS}
        rows, _paced = gen._profile_rows({"id": "churn", "conns": [524288]}, {"churn-524288": ROWS}, meta)
        self.assertEqual([r["fw"] for _rank, r, _v in rows], ORDER)
        self.assertEqual([rank for rank, _r, _v in rows], list(range(1, len(ORDER) + 1)))
        self.assertEqual([gen._churn_text(r) for _rank, r, _v in rows], HELD)
        # none held, no hold reached: nothing to take away from
        self.assertEqual(gen._churn_score(ROWS[-1]), 0.0)

    def test_other_profiles_still_rank_on_rps(self):
        meta = {r["fw"]: {"type": "flagship"} for r in ROWS}
        rows, _paced = gen._profile_rows({"id": "uneven-con", "conns": [64000]},
                                         {"uneven-con-64000": ROWS}, meta)
        self.assertEqual([r["fw"] for _rank, r, _v in rows],
                         [r["fw"] for r in sorted(ROWS, key=lambda r: -r["rps"])])

    def test_the_comparison_pages_leave_churn_out(self):
        profiles = [{"id": "churn", "conns": [524288]}, {"id": "baseline", "conns": [4096]}]
        results = {"churn-524288": [{"fw": "a"}, {"fw": "b"}], "baseline-4096": [{"fw": "a"}, {"fw": "b"}]}
        self.assertEqual([k for k, _p, _c in gen._cmp_views(profiles, results, {"a", "b"})], ["baseline-4096"])

    def test_the_page_script_ranks_and_prints_the_same(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        fns = page_functions("churnHeld", "churnP99", "churnScore", "fmtUs", "churnParts", "churnText")
        out = node(fns + """
var rows = %s;
// profileModel()'s rank, and the composite column's sort on each cell's v
var ranked = rows.slice().sort(function(a,b){ return churnScore(b)-churnScore(a); });
console.log(JSON.stringify({rank: ranked.map(function(r){ return r.fw; }),
                            cells: ranked.map(churnText),
                            parts: ranked.map(churnParts),
                            scores: ranked.map(churnScore)}));
""" % json.dumps(ROWS))
        self.assertEqual(out["rank"], ORDER)
        self.assertEqual(out["cells"], CELLS)
        # a rack bay puts the p99 under the steps
        self.assertEqual(out["parts"], PARTS)
        for held, (r, score) in zip([19, 19, 18, 8, 5, 0], zip([r for fw in ORDER for r in ROWS if r["fw"] == fw],
                                                                out["scores"])):
            # the share of the plan held, less under one step for the p99; the static
            # page's copy gives the same
            self.assertTrue(max(0, 1000 * (held - 1) / 19) <= score <= 1000 * held / 19, (held, score))
            self.assertAlmostEqual(score, gen._churn_score(r), places=6)

    def test_the_popup_lists_every_window(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        fns = page_functions("esc", "fmtK", "churnHeld", "fmtUs", "churnDtRows", "churnStepsHtml")
        row = {"fw": "x", "churn_steps_held": 2, "churn_steps_total": 9, "churn_stopped": "p99",
               "churn_get_p99_us": None, "churn_steps": STEPS}
        head, table, none = node(fns + "\nvar r=%s; console.log(JSON.stringify([churnDtRows(r), churnStepsHtml(r), "
                                       "churnStepsHtml({})]));" % json.dumps(row))
        self.assertIn('<td class="k">Steps held</td><td class="v">2 of 9 (stopped: p99)</td>', head)
        self.assertIn('<td class="v">not reached</td>', head)
        self.assertNotIn("Top rate", head)
        self.assertEqual(table.count("<tr"), 1 + len(STEPS))
        self.assertIn("<th>Sessions/s</th><th>Req/s</th><th>GET p99</th><th>/spin p99</th><th>Connect p99</th>"
                      "<th>Reconn.</th><th>CPU</th><th>Busiest</th>", table)
        self.assertIn("<tr><td>1</td><td>636</td><td>29k</td><td>510 \u00b5s</td>"
                      "<td>900 \u00b5s / 3.1 ms / 14.0 ms</td><td>80 \u00b5s</td><td>0</td><td>640%</td>"
                      "<td>31%</td><td>\u2713</td></tr>", table)
        self.assertIn('<tr class="fail"><td>2</td><td>1,589</td><td>74k</td><td>2.00 s</td>', table)
        self.assertIn("<td>12</td><td>1600%</td><td>100%</td><td>p99</td></tr>", table)
        # the step measured again
        self.assertIn("<tr><td>2r</td>", table)
        self.assertIn("<td>-</td><td>0</td><td>1610%</td><td>-</td>", table)
        self.assertEqual(none, "")


if __name__ == "__main__":
    unittest.main()
