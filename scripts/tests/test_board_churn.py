"""How the board ranks and shows churn, in both of its copies: the page's script
(churnRank(), churnScore(), churnText() and the popup's churnStepsHtml() in
site/leaderboard/index.html) and the static page gen_leaderboard_data.py writes
for it (_profile_rows(), _churn_rank(), _fmt_us()).

churn ranks on the steps of its plan an entry held, most first, then on the
GET's p99 over the 80% hold, lowest first; an entry that never held the hold
has no p99 and comes after those that did. Its rps is only the last step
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

# One profile's rows, as the results files keep them. In the order they should
# rank: steps held, then the GET's p99 at the hold, then rps, as everywhere on
# the board.
ROWS = [
    {"fw": "five-a", "churn_steps_held": 5, "churn_steps_total": 9, "churn_get_p99_us": None, "rps": 200000},
    {"fw": "full-slow", "churn_steps_held": 9, "churn_steps_total": 9, "churn_get_p99_us": 52000, "rps": 264000},
    {"fw": "six", "churn_steps_held": 6, "churn_steps_total": 9, "churn_get_p99_us": 3000, "rps": 235000},
    {"fw": "full-fast", "churn_steps_held": 9, "churn_steps_total": 9, "churn_get_p99_us": 800, "rps": 263000},
    {"fw": "five-b", "churn_steps_held": 5, "churn_steps_total": 9, "rps": 210000},
    {"fw": "eight", "churn_steps_held": 8, "churn_steps_total": 9, "churn_get_p99_us": 1200, "rps": 235500},
    {"fw": "none", "churn_steps_held": 0, "churn_steps_total": 9, "churn_get_p99_us": None, "rps": 0},
]
ORDER = ["full-fast", "full-slow", "eight", "six", "five-b", "five-a", "none"]
HELD = ["9/9", "9/9", "8/9", "6/9", "5/9", "5/9", "0/9"]
CELLS = ["9/9 \u00b7 800 \u00b5s", "9/9 \u00b7 52.0 ms", "8/9 \u00b7 1.2 ms", "6/9 \u00b7 3.0 ms", "5/9", "5/9", "0/9"]
LATENCIES = [0, 999, 1000, 1049, 1050, 99_949, 99_950, 117_400, 999_499, 999_500, 1_054_999, 5_000_000]

STEPS = [
    {"step": 1, "retry": False, "rate": 636, "load_pct": 10.0, "rps": 29447, "get_p99_us": 510, "p99_us": 900,
     "cpu_pct": 640.2, "mem_mib": 310.0, "busiest_pct": 31.0, "hot_share": 0.0, "pass": True, "fail": None},
    {"step": 2, "retry": False, "rate": 1589, "load_pct": 25.0, "rps": 73571, "get_p99_us": 2_000_000,
     "p99_us": 2_400_000, "cpu_pct": 1600.0, "mem_mib": 600.0, "busiest_pct": 100.0, "hot_share": 0.42,
     "pass": False, "fail": "p99"},
    {"step": 2, "retry": True, "rate": 1589, "load_pct": 25.0, "rps": 73600, "get_p99_us": 900, "p99_us": 1500,
     "cpu_pct": 1610.0, "mem_mib": 610.0, "busiest_pct": 60.0, "hot_share": None, "pass": True, "fail": None},
]


def page_functions(*names):
    """Each function, whole, as the page has it: from its line to the brace that closes it."""
    src = (ROOT / "site/leaderboard/index.html").read_text(encoding="utf-8")
    out = []
    for name in names:
        # the page's script, not the first paint's, which has an esc() of its own
        start = re.search(r"^\s*function %s\(" % name, src[src.index("function lbBoot"):], re.M).start() \
            + src.index("function lbBoot")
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
        # a tie takes its ranks in the order the rows come, as on the board
        self.assertEqual(sorted(rank for rank, _r, _v in rows), list(range(1, len(ORDER) + 1)))
        self.assertEqual([rank for rank, _r, _v in rows][:4], [1, 2, 3, 4])
        self.assertEqual([gen._churn_text(r) for _rank, r, _v in rows], HELD)

    def test_other_profiles_still_rank_on_rps(self):
        meta = {r["fw"]: {"type": "flagship"} for r in ROWS}
        rows, _paced = gen._profile_rows({"id": "uneven-con", "conns": [64000]},
                                         {"uneven-con-64000": ROWS}, meta)
        self.assertEqual([r["fw"] for _rank, r, _v in rows],
                         [r["fw"] for r in sorted(ROWS, key=lambda r: -r["rps"])])

    def test_the_page_script_ranks_and_prints_the_same(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        fns = page_functions("churnHeld", "churnP99", "churnRank", "churnScore", "fmtUs", "churnText")
        out = node(fns + """
var rows = %s;
// profileModel()'s comparator, sorted on churn, highest first
var byRank = rows.slice().sort(function(a,b){ var x=churnRank(a), y=churnRank(b); if(x<y) return 1; if(x>y) return -1; return (b.rps||0)-(a.rps||0); });
// the composite column's sort, on each cell's v
var byScore = rows.slice().sort(function(a,b){ return (churnScore(b)-churnScore(a)) || (b.rps||0)-(a.rps||0); });
console.log(JSON.stringify({rank: byRank.map(function(r){ return r.fw; }),
                            score: byScore.map(function(r){ return r.fw; }),
                            cells: byRank.map(churnText),
                            bars: byRank.map(churnScore),
                            lat: %s.map(fmtUs)}));
""" % (json.dumps(ROWS), json.dumps(LATENCIES)))
        self.assertEqual(out["rank"], ORDER)
        self.assertEqual(out["score"], ORDER)
        self.assertEqual(out["cells"], CELLS)
        # the bar is the share of the plan held, less under one step for the p99
        for held, bar in zip([9, 9, 8, 6, 5, 5, 0], out["bars"]):
            self.assertTrue(1000 * (held - 1) / 9 < bar <= 1000 * held / 9, (held, bar))
        # the static page prints latencies as the script does
        self.assertEqual(out["lat"], [gen._fmt_us(u) for u in LATENCIES])

    def test_the_popup_lists_every_window(self):
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        fns = page_functions("esc", "fmtK", "churnHeld", "fmtUs", "churnDtRows", "churnStepsHtml")
        row = {"fw": "x", "churn_steps_held": 2, "churn_steps_total": 9, "churn_stopped": "p99",
               "churn_get_p99_us": None, "churn_max_rate": 1589, "churn_steps": STEPS}
        out = node(fns + "\nvar r=%s; console.log(JSON.stringify([churnDtRows(r), churnStepsHtml(r), churnStepsHtml({})]));"
                   % json.dumps(row))
        head, table, none = out
        self.assertIn("<td class=\"k\">Steps held</td><td class=\"v\">2 of 9 (stopped: p99)</td>", head)
        self.assertIn("<td class=\"v\">not reached</td>", head)
        self.assertIn("1,589 sessions/s", head)
        self.assertEqual(table.count("<tr"), 1 + len(STEPS))
        self.assertIn("<tr><td>1</td><td>10%</td><td>29k</td><td>510 \u00b5s</td><td>900 \u00b5s</td><td>640%</td>"
                      "<td>31%</td><td>0.00</td><td>\u2713</td></tr>", table)
        self.assertIn("<tr class=\"fail\"><td>2</td><td>25%</td><td>74k</td><td>2.00 s</td>", table)
        self.assertIn("<td>p99</td></tr>", table)
        self.assertIn("<tr><td>2r</td>", table)
        self.assertIn("<td>60%</td><td>-</td>", table)
        self.assertEqual(none, "")


if __name__ == "__main__":
    unittest.main()
