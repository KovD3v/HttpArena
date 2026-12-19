"""benchmark-pr.yml's "Post results to PR" step: the tables it builds from the run's logs.

uneven-cost is ranked on how much of the /spin rate an entry held once /spin moved onto
two of its CPUs. Its rps stays near the offered rate either way, so a comment that shows
only rps shows nine entries that look the same.
"""
import pathlib
import subprocess
import sys
import tempfile
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]

UNEVEN = """=== {fw} / uneven-cost / 64000c (tool=gcannon) ===
gcannon: skew: 1024 connections on 2 of 63 server CPUs took the second request, the other 62976 the first; settling for 10s
=== Best: {rps} req/s (CPU: 964.5%, Mem: 1.9GiB) ===
=== Uneven-cost: /spin even 1.0000 of its rate (p99 1841.0us), skewed {spin} (p99 {spin_p99}) | GET skewed 0.9916 (p99 93.0us) | {rps} of 256000 req/s offered | CPU even 1188.5%, skewed 964.5% | 1024 connections on 2 of 63 server CPUs took /spin | readings agree 0.8930 | connections the server closed 0 ===
"""

CHURN = """=== {fw} / churn / 524288c (tool=gcannon) ===
gcannon: step 1 begins, 636 sessions/s
[churn] step 1 window: server CPU 640%, memory 310 MiB, 72 threads, busiest 31%, hot 0.00
=== Best: {rps} req/s (CPU: 4100.0%, Mem: 1.2GiB) ===
=== Churn: held {held} steps (stopped: {stopped}) | hold 5084/s, 80% of 64 CPUs: {hold} | top held {top} | reconnects 0 ===
"""

BASELINE = """=== {fw} / baseline / 512c (tool=gcannon) ===
=== Best: 1200000 req/s (CPU: 3100.0%, Mem: 120MiB) ===
"""


def comment_program():
    """The Python the step runs with python3 -c, its paths moved under tmp."""
    lines = (ROOT / ".github/workflows/benchmark-pr.yml").read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "- name: Post results to PR")
    first = next(i for i in range(start, len(lines)) if lines[i].strip() == "python3 -c '")
    last = next(i for i in range(first, len(lines)) if lines[i].strip().startswith("' \"$FAILED\" $LIST"))
    indent = len(lines[first]) - len(lines[first].lstrip())
    return "\n".join(line[indent:] for line in lines[first + 1:last]) + "\n"


class CommentTableTests(unittest.TestCase):
    def body(self, logs, failed=""):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            program = comment_program().replace("/tmp/bench_logs", str(tmp / "logs")) \
                                       .replace("/tmp/bench_body.txt", str(tmp / "body.txt"))
            (tmp / "logs").mkdir()
            for fw, text in logs.items():
                (tmp / "logs" / (fw + ".log")).write_text(text)
            subprocess.run([sys.executable, "-c", program, failed, *logs], cwd=ROOT, check=True,
                           capture_output=True, text=True)
            return (tmp / "body.txt").read_text()

    def test_uneven_cost_rows_show_the_spin_share(self):
        body = self.body({
            "alpha": UNEVEN.format(fw="alpha", rps=251741, spin="0.4749", spin_p99="5000000.0us"),
            "beta": UNEVEN.format(fw="beta", rps=255941, spin="0.9998", spin_p99="3577.0us"),
        })
        self.assertIn("| Test | Conn | /spin held | /spin p99 | GET p99 | Same CPU | RPS | CPU | Mem | Δ RPS | Δ Mem |", body)
        self.assertIn("| uneven-cost | 64000 | 1.00 → **0.47** | 1.8 ms → ≥5 s | 93 µs | 0.89 | 251,741 | 964.5% | 1.9GiB |", body)
        self.assertIn("| uneven-cost | 64000 | 1.00 → 1.00 | 1.8 ms → 3.6 ms | 93 µs | 0.89 | 255,941 |", body)
        self.assertNotIn("| Test | Conn | RPS | CPU | Mem |", body)
        self.assertEqual(body.count("_uneven-cost, before → after"), 1)
        self.assertTrue(body.startswith("_uneven-cost, before → after"))

    def test_a_run_of_several_profiles_keeps_both_tables(self):
        body = self.body({"alpha": BASELINE.format(fw="alpha")
                          + UNEVEN.format(fw="alpha", rps=251741, spin="0.4749", spin_p99="5000000.0us")})
        self.assertIn("| baseline | 512 | 1,200,000 | 3100.0% | 120MiB |", body)
        self.assertIn("| uneven-cost | 64000 | 1.00 → **0.47** |", body)
        self.assertLess(body.index("| baseline |"), body.index("| uneven-cost |"))

    def test_other_profiles_are_left_as_they_were(self):
        body = self.body({"alpha": BASELINE.format(fw="alpha")})
        self.assertIn("| Test | Conn | RPS | CPU | Mem | Δ RPS | Δ Mem |", body)
        self.assertNotIn("/spin", body)

    def test_churn_rows_show_the_steps_held_and_the_hold(self):
        body = self.body({
            "alpha": CHURN.format(fw="alpha", rps=264836, held="9/9", stopped="end",
                                  hold="GET p99 1234.0us, hot 0.02, busiest thread 91.5%",
                                  top="5720/s, 90%: 264836 req/s, p99 3400.0us, CPU 5800.0%"),
            "beta": CHURN.format(fw="beta", rps=206000, held="5/9", stopped="p99", hold="not reached",
                                 top="4449/s, 70%: 206000 req/s, p99 640000.0us, CPU 4400.0%"),
        })
        self.assertIn("| Test | Held | Stopped | GET p99 at 80% | Hot at 80% | Busiest at 80% | Top rate held | RPS | CPU | Mem |", body)
        self.assertIn("| churn | 9/9 | end | 1.2 ms | 0.02 | 91.5% | 5,720/s (90%) | 264,836 | 4100.0% | 1.2GiB |", body)
        self.assertIn("| churn | 5/9 | p99 | not reached | — | — | 4,449/s (70%) | 206,000 |", body)
        self.assertNotIn("| Test | Conn | RPS | CPU | Mem |", body)
        self.assertTrue(body.startswith("_churn: **Held**"))
        self.assertEqual(body.count("_churn: **Held**"), 1)

    def test_churn_next_to_other_profiles(self):
        body = self.body({"alpha": BASELINE.format(fw="alpha")
                          + UNEVEN.format(fw="alpha", rps=251741, spin="0.4749", spin_p99="5000000.0us")
                          + CHURN.format(fw="alpha", rps=264836, held="9/9", stopped="end",
                                         hold="GET p99 1234.0us, hot 0.02, busiest thread 91.5%",
                                         top="5720/s, 90%: 264836 req/s, p99 3400.0us, CPU 5800.0%")})
        self.assertLess(body.index("| baseline |"), body.index("| uneven-cost |"))
        self.assertLess(body.index("| uneven-cost |"), body.index("| churn | 9/9 |"))
        self.assertTrue(body.startswith("_uneven-cost, before → after"))
        self.assertIn("_churn: **Held**", body)

    def test_a_value_the_run_did_not_measure_is_printed_as_it_came(self):
        body = self.body({"alpha": UNEVEN.format(fw="alpha", rps=251741, spin="n/a", spin_p99="n/a")})
        self.assertIn("| uneven-cost | 64000 | 1.00 → n/a | 1.8 ms → n/a |", body)


if __name__ == "__main__":
    unittest.main()
