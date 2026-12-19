"""The churn profile: its gcannon adapter (scripts/lib/tools/gcannon.sh) - the
arguments, the run under scripts/churn.py and its timeout, the parser - then
scripts/churn.py itself, against a stand-in gcannon that prints session mode's
marks, timeline and report while it moves a fake cgroup's counters and burns a
thread of its own, and the row benchmark.sh saves from it.

Nothing listens and no server is measured. The stand-in's report has gcannon
0.17.0's shape; churn.py reads only the fields it needs."""

import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "scripts/lib/tools/gcannon.sh"
CHURN = ROOT / "scripts/churn.py"
sys.path.insert(0, str(ROOT / "scripts"))
import churn  # noqa: E402


def adapter(script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(ADAPTER)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


def keys(out):
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


# ── The adapter ──────────────────────────────────────────────────────────────

class AdapterTests(unittest.TestCase):
    def test_args(self):
        r = adapter('PORT=8080 THREADS=64 REQUESTS_DIR=/req gcannon_build_args churn 524288 1 5s 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        args = r.stdout.split("\n")
        # churn.py's own flags, then gcannon's
        self.assertEqual(args[:9], ["--churn--", "--conns", "524288", "--port", "8080",
                                    "--probe", "127.0.0.2,127.0.0.32", "--args--", "http://127.0.0.1:8080/"])
        line = " ".join(args)
        for want in ("--raw /req/get.raw,/req/churn-spin-medium.raw,/req/churn-spin-heavy.raw,/req/churn-spin-huge.raw",
                     "--session-rate 636,1271,1907,2542,3178,3813,4449,5084,5084,5084,5084,5084,5084,5084,5084,5084,"
                     "5084,5402,5720",
                     "--session-mix 80,15,4,1",
                     "--session-requests 1-9:20,10-24:20,25:15,26-99:25,100:15,101-200:5",
                     "--session-think 10ms:50,2s:50", "-c 524288", "-t 64", "-d 30s",
                     "--ramp-p99 1s", "--ramp-tries 2", "--addr-span 32", "--seed 20261219", "--json"):
            self.assertIn(want, line)
        # windows back to back from the first second: no settle, not even a 0
        for no in (" -p ", " -r ", "--rate ", "--settle"):
            self.assertNotIn(no, line)

    def test_the_plan_is_set_from_the_environment(self):
        r = adapter('PORT=8080 THREADS=1 REQUESTS_DIR=/req gcannon_build_args churn 512 1 5s 0',
                    CHURN_RATES="20,40", CHURN_WINDOW="3", CHURN_ADDR_SPAN="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = " ".join(r.stdout.split("\n"))
        for want in ("--churn-- --conns 512 --port 8080 --args--", "--session-rate 20,40", "-d 3s",
                     "--addr-span 1", "-t 1", "-c 512"):
            self.assertIn(want, line)
        # one address: nothing to probe
        self.assertNotIn("--probe", line)

    def test_the_timeout_covers_every_step_at_its_longest(self):
        # 19 steps x 2 windows of 30 s + 300 s
        self.assertEqual(adapter("_churn_timeout").stdout.strip(), "1440")
        # 4 steps x 2 windows of 3 s + 300 s
        self.assertEqual(adapter("_churn_timeout", CHURN_RATES="20,40,40,40", CHURN_WINDOW="3").stdout.strip(), "324")

    def test_the_run_goes_under_churn_py_on_gcannons_cpus(self):
        script = ('timeout() { echo "$@"; }\n_cgroup_cpu_path() { printf /cg/cpu.stat; }\n'
                  'held_conn_limits() { echo "2097152 96g"; }\n'
                  'GCANNON_MODE=native GCANNON_CPUS=64-127 GCANNON=gcannon SCRIPT_DIR=/s CONTAINER_NAME=srv\n'
                  'gcannon_run --churn-- --conns 524288 --port 8080 --probe 127.0.0.2,127.0.0.32 '
                  '--args-- http://127.0.0.1:8080/ -c 524288\n')
        r = adapter(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(),
                         "-k 60 1440 taskset -c 64-127 python3 /s/churn.py --conns 524288 --port 8080 "
                         "--probe 127.0.0.2,127.0.0.32 --cpu-stat /cg/cpu.stat -- taskset -c 64-127 env "
                         "LD_LIBRARY_PATH=/usr/lib gcannon --args-- http://127.0.0.1:8080/ -c 524288")

    def test_docker_mode_gives_gcannon_the_fleets_open_files(self):
        script = ('timeout() { echo "$@"; }\n_cgroup_cpu_path() { return 1; }\n'
                  'held_conn_limits() { echo "2097152 96g"; }\n'
                  'GCANNON_MODE=docker GCANNON_CPUS=0 GCANNON_IMAGE=gcannon:latest SCRIPT_DIR=/s '
                  'CONTAINER_NAME=srv REQUESTS_DIR=/req\n'
                  'gcannon_run --churn-- --conns 512 --port 8080 --args-- http://127.0.0.1:8080/\n')
        out = adapter(script).stdout
        self.assertIn("-- docker run --rm --network host --cpuset-cpus=0 --security-opt seccomp=unconfined "
                      "--ulimit memlock=-1:-1 --ulimit nofile=2097152:2097152 -v /req:/req:ro gcannon:latest "
                      "--args--", out)
        self.assertNotIn("--cpu-stat", out)


SUMMARY = {
    "steps_held": 8, "steps_total": 9, "stopped": "p99", "get_p99_us": 1234,
    "last": {"step": 8, "rps": 235103, "p50_us": 120, "p99_us": 3400, "p999_us": 9000,
             "cpu_pct": 4100.0, "mem_mib": 1234.5},
    "status": {"2xx": 50000000, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0},
    "reconnects": 12, "window_sec": 30,
    "line": "held 8/9 steps (stopped: p99) | hold: GET p99 1234.0us, busiest thread 100.0% | "
            "last held, step 8: 235103 req/s, p99 3400.0us, CPU 4100.0% | reconnects 12",
    "steps": [{"step": 1, "rate": 636, "pass": True}, {"step": 9, "rate": 5720, "pass": False, "fail": "p99"}],
}


class ParseTests(unittest.TestCase):
    def test_parse(self):
        r = adapter('gcannon_parse churn "$OUT"', OUT=json.dumps(SUMMARY))
        self.assertEqual(r.returncode, 0, r.stderr)
        k = keys(r.stdout)
        self.assertEqual(k["rps"], "235103")
        self.assertEqual((k["p50_lat"], k["p99_lat"], k["p999_lat"]), ("120.0us", "3400.0us", "9000.0us"))
        self.assertEqual((k["status_2xx"], k["status_4xx"], k["reconnects"]), ("50000000", "0", "12"))
        self.assertEqual(k["duration"], "30s")
        # the last window held: its CPU and memory replace the run's sampled ones
        self.assertEqual((k["cpu_pct_window"], k["server_mem_mib"]), ("4100.0", "1234.5"))
        self.assertEqual((k["churn_steps_held"], k["churn_steps_total"]), ("8", "9"))
        self.assertEqual((k["churn_get_p99_us"], k["churn_stopped"]), ("1234", "p99"))
        self.assertNotIn("churn_max_rate", k)
        self.assertEqual(json.loads(k["churn_steps"]), SUMMARY["steps"])
        self.assertEqual(k["churn_summary"], SUMMARY["line"])

    def test_a_run_that_never_reached_the_hold(self):
        d = dict(SUMMARY, steps_held=0, get_p99_us=None, last=None, status={})
        k = keys(adapter('gcannon_parse churn "$OUT"', OUT=json.dumps(d)).stdout)
        self.assertEqual((k["rps"], k["churn_steps_held"], k["churn_get_p99_us"]), ("0", "0", "null"))
        self.assertNotIn("cpu_pct_window", k)
        self.assertNotIn("server_mem_mib", k)

    def test_no_run_is_a_failed_run(self):
        r = adapter('gcannon_parse churn "$OUT"',
                    OUT=json.dumps({"churn_error": "churn needs gcannon >= 0.17.0 (session mode: --session-rate)"}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("needs gcannon >= 0.17.0", r.stderr)
        self.assertNotIn("rps=", r.stdout)
        r = adapter('gcannon_parse churn "$OUT"', OUT="Traceback (most recent call last): ...")
        self.assertNotEqual(r.returncode, 0)


# ── The windows and the thread figures ───────────────────────────────────────

def step(n, rate, ok, get_p99, **kw):
    """One sessions.steps entry, as gcannon 0.17.0 prints it."""
    return {"step": n, "rate": rate, "retry": kw.get("retry", False), "elapsed_sec": 30.0,
            "arrivals": rate * 30, "dropped": 0, "completed": rate * 30, "failed": 0, "open": rate * 45,
            "silent": 0, "requests": rate * 1389, "responses": rate * 1389,
            "rps": rate * 46.3, "latency_us": {"p50": 100, "p90": 200, "p99": 400 + get_p99, "p999": 900 + get_p99},
            "connect_us": {"p50": 30, "p99": 80, "samples": rate * 30},
            "per_template": [{"responses": 1, "latency_us": {"p50": 90, "p99": get_p99, "p999": get_p99}},
                             {"responses": 1, "latency_us": {"p50": 400, "p99": 900, "p999": 1000}}],
            "reconnects": 1, "retried": 0, "errors": {"connect": 0, "read": 0},
            "status": {"2xx": rate * 1389 - (0 if ok else 3), "3xx": 0, "4xx": 0 if ok else 3, "5xx": 0, "other": 0},
            "pass": ok, "fail": None if ok else "p99"}


class WindowTests(unittest.TestCase):
    def test_a_record_is_what_the_popup_shows(self):
        w = {"cpu_open": 1_000_000, "cpu_close": 31_000_000, "t_open": 10.0, "t_close": 40.0, "busiest_pct": 97.24}
        r = churn.record(step(3, 5084, True, 700), w)
        self.assertEqual(r, {"step": 3, "rate": 5084, "pass": True, "fail": None,
                             "rps": round((5084 * 1389) / 30.0), "tpl_p99_us": [700, 900], "connect_p99_us": 80,
                             "reconnects": 1, "cpu_pct": 100.0, "busiest_pct": 97.2})

    def test_rps_counts_the_2xx_alone(self):
        s = dict(step(1, 636, True, 500), elapsed_sec=30.0, rps=20000.0,
                 status={"2xx": 594000, "3xx": 0, "4xx": 0, "5xx": 6000, "other": 0})
        self.assertEqual(churn.record(s, {})["rps"], 19800)

    def test_a_window_without_its_marks_gets_no_other_windows_figures(self):
        steps = [step(1, 636, True, 500), step(2, 1589, False, 9000), step(2, 1589, True, 700)]
        windows = [{"step": 1, "cpu_open": 0}, {"step": 2, "cpu_open": 1}]   # step 2's retry was never marked
        pairs = churn.match(steps, windows)
        self.assertEqual([w for _s, w in pairs], [windows[0], windows[1], {}])

    def test_the_plans_hold_is_its_ten_80_percent_steps(self):
        rates = [int(r) for r in "636,1271,1907,2542,3178,3813,4449,5084,5084,5084,5084,5084,5084,5084,5084,"
                 "5084,5084,5402,5720".split(",")]
        # a GET p99 that grows step by step: the hold's worst is step 17's, not 18's or 19's
        steps = [step(i, r, True, 100 * i) for i, r in enumerate(rates, 1)]
        pairs = churn.match(steps, [])
        recs = [churn.record(s, w) for s, w in pairs]
        d = churn.summarize({"rates": rates, "stopped": "end", "window_sec": 30}, pairs, recs)
        self.assertEqual((d["steps_held"], d["steps_total"], d["get_p99_us"]), (19, 19, 1700))
        self.assertTrue(d["line"].startswith("held 19/19 steps (stopped: end) | hold: GET p99 1700.0us"), d["line"])

    def test_the_hold_is_the_steps_whose_rate_repeats(self):
        rates = [636, 1589, 5084, 5084, 5720]
        steps = [step(1, 636, True, 500), step(2, 1589, True, 600), step(3, 5084, False, 9000),
                 step(3, 5084, True, 700, retry=True), step(4, 5084, True, 800), step(5, 5720, False, 2_000_000),
                 step(5, 5720, False, 1_900_000, retry=True)]
        pairs = churn.match(steps, [])
        recs = [churn.record(s, w) for s, w in pairs]
        d = churn.summarize({"rates": rates, "stopped": "p99", "window_sec": 30}, pairs, recs)
        self.assertEqual((d["steps_held"], d["steps_total"], d["stopped"]), (4, 5, "p99"))
        # the hold is steps 3 and 4: the worst GET p99 of their windows that passed
        self.assertEqual(d["get_p99_us"], 800)
        self.assertEqual(d["last"]["step"], 4)
        self.assertEqual(d["reconnects"], 4)
        self.assertEqual(d["status"]["2xx"], (636 + 1589 + 5084 * 2) * 1389)
        self.assertTrue(d["line"].startswith("held 4/5 steps (stopped: p99) | hold: GET p99 800.0us, busiest thread n/a "
                                             "| last held, step 4: "), d["line"])
        # a plan that repeats no rate has no hold
        d = churn.summarize({"rates": [636, 1589]}, pairs[:2], recs[:2])
        self.assertIsNone(d["get_p99_us"])
        self.assertIn("| hold: not reached |", d["line"])

    def test_busiest_is_the_most_one_thread_ran_over_the_window(self):
        s = 1_000_000_000
        at_open = {1: 5 * s, 2: 9 * s, 3: 1 * s}
        at_close = {1: 5 * s + 29 * s // 10, 2: 9 * s + 1 * s, 3: 1 * s, 4: 2 * s}
        # thread 1 ran 2.9 s of a 3 s window; 4 was born in the window and ran 2 s
        self.assertAlmostEqual(churn.busiest_pct(at_open, at_close, 3.0), 2.9 / 3 * 100)
        self.assertIsNone(churn.busiest_pct(None, at_close, 3.0))
        self.assertIsNone(churn.busiest_pct({}, {}, 3.0))
        # a thread's number taken by a new one, with less CPU time than the old, is left out
        self.assertAlmostEqual(churn.busiest_pct({1: 9 * s}, {1: 1 * s, 2: s}, 2.0), 50.0)

    def test_the_threads_of_the_cgroup_and_below(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            cg, proc = tmp / "cg", tmp / "proc"
            (cg / "sub").mkdir(parents=True)
            (cg / "cgroup.threads").write_text("101\n")
            (cg / "sub" / "cgroup.threads").write_text("102\n")
            for tid in (101, 102):
                (proc / str(tid)).mkdir(parents=True)
            self.assertEqual(churn.cgroup_threads(str(cg)), {101, 102})
            (proc / "101" / "schedstat").write_text("5000000000 0 0\n")
            # no schedstat: utime + stime, in clock ticks
            tick = churn.CLK_TCK
            (proc / "102" / "stat").write_text("102 (a (b) c) S 1 1 1 0 -1 0 0 0 0 0 %d %d 0 0\n" % (3 * tick, tick))
            self.assertEqual(churn.threads_cpu(str(cg), str(proc)), {101: 5_000_000_000, 102: 4_000_000_000})
            self.assertIsNone(churn.thread_cpu_ns(103, str(proc)))
            self.assertIsNone(churn.threads_cpu(None))


# ── churn.py, with a stand-in gcannon ────────────────────────────────────────

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, sys, threading, time
    if "--version" in sys.argv:
        print("gcannon " + os.environ["FAKE_VERSION"])
        sys.exit(0)
    cg = os.environ["FAKE_CGROUP"]
    def put(path, text):
        with open(path + ".tmp", "w") as f:
            f.write(text)
        os.replace(path + ".tmp", path)
    # A thread of the stand-in's own stands for the server's busiest: it spins
    # inside the windows. The cgroup lists it and the (sleeping) main thread,
    # read from the real /proc.
    busy = threading.Event()
    def burn():
        while True:
            busy.wait()
            while busy.is_set():
                pass
    t = threading.Thread(target=burn, daemon=True)
    t.start()
    time.sleep(0.05)
    put(os.path.join(cg, "cgroup.threads"), "%d\\n%d\\n" % (threading.get_native_id(), t.native_id))
    def counters(cpu, current):
        put(os.path.join(cg, "cpu.stat"), "usage_usec %d\\nuser_usec 0\\n" % cpu)
        put(os.path.join(cg, "memory.current"), "%d\\n" % current)
        put(os.path.join(cg, "memory.stat"), "anon 0\\ninactive_file %d\\n" % (1 << 20))
    def say(msg):
        sys.stderr.buffer.write(msg.encode() if isinstance(msg, str) else msg)
        sys.stderr.flush()
    windows = json.loads(os.environ["FAKE_WINDOWS"])   # [step, rate, pass, GET p99, marked] as measured
    steps, seen = [], set()
    say(b"gcannon: a line that is not UTF-8 \\xff\\xfe\\n")
    for i, (step, rate, ok, get_p99, marked) in enumerate(windows, 1):
        if step not in seen:
            say("gcannon: step %d begins, %d sessions/s\\n" % (step, rate))
        say("gcannon: %.1fs, step %d: %d open, 1.06K arrived, 639 done, 759 req/s, p50 254.60ms, p99 501.10ms\\n"
            % (i * 5.0, step, rate * 45))
        counters(i * 10_000_000, (100 + i) << 20)
        if marked:
            say("gcannon: step %d window open, %d sessions/s\\n" % (step, rate))
        busy.set()
        time.sleep(float(os.environ["FAKE_WINDOW_SEC"]))
        busy.clear()
        counters(i * 10_000_000 + 500_000, (200 + i) << 20)
        if marked:
            say("gcannon: step %d window closed\\n" % step)
        time.sleep(0.05)
        steps.append({"step": step, "rate": rate, "retry": step in seen, "elapsed_sec": 0.6, "arrivals": rate,
                      "dropped": 0, "completed": rate, "failed": 0, "open": rate * 45,
                      "silent": 0, "requests": rate * 46, "responses": rate * 46, "rps": rate * 46 / 0.6,
                      "latency_us": {"p50": 100, "p90": 200, "p99": 400 + get_p99, "p999": 900 + get_p99, "samples": 1},
                      "connect_us": {"p50": 30, "p99": 80, "samples": rate},
                      "per_template": [{"responses": 1, "latency_us": {"p50": 90, "p99": get_p99, "p999": get_p99}},
                                       {"responses": 1, "latency_us": {"p50": 400, "p99": 900, "p999": 1000}}],
                      "reconnects": 1, "retried": 0, "errors": {"connect": 0, "read": 0},
                      "status": {"2xx": rate * 46 - (0 if ok else 3), "3xx": 0, "4xx": 0 if ok else 3, "5xx": 0, "other": 0},
                      "pass": ok, "fail": None if ok else "p99", "unknown_field": [1, 2]})
        seen.add(step)
    if os.environ.get("FAKE_NO_REPORT"):
        sys.exit(143)   # what SIGTERM leaves: no report
    rates = json.loads(os.environ["FAKE_RATES"])
    print(json.dumps({"version": os.environ["FAKE_VERSION"], "something_new": {"x": 1},
                      "sessions": {"rates": rates, "settle_sec": 0, "window_sec": 1, "stopped": os.environ["FAKE_STOPPED"],
                                   "max_rate": 0, "best": -1, "p99_max_us": None, "steps": steps, "timeline": []}}))
    sys.exit(0 if any(s["pass"] for s in steps) else 1)
    ''')

# A plan of five steps whose third rate repeats (the hold): step 3 fails its
# first window and passes the second, step 5 fails both. [step, rate, pass, GET p99, marked]
RATES = [636, 1589, 5084, 5084, 5720]
WINDOWS = [[1, 636, True, 500, True], [2, 1589, True, 600, True], [3, 5084, False, 9000, True],
           [3, 5084, True, 700, True], [4, 5084, True, 800, True], [5, 5720, False, 2_000_000, True],
           [5, 5720, False, 1_900_000, True]]


class ChurnRunTests(unittest.TestCase):
    def run_churn(self, windows=WINDOWS, rates=RATES, version="0.17.0", stopped="p99", probe="",
                  port=8080, window_sec=0.4, no_report=False):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            fake = tmp / "gcannon"
            fake.write_text(FAKE)
            fake.chmod(0o755)
            cg = tmp / "cg"
            cg.mkdir()
            (cg / "cpu.stat").write_text("usage_usec 0\n")
            (cg / "cgroup.threads").write_text("")
            r = subprocess.run(
                [sys.executable, str(CHURN), "--conns", "512", "--port", str(port),
                 "--cpu-stat", str(cg / "cpu.stat"), *(["--probe", probe] if probe else []),
                 "--", sys.executable, str(fake), "--args--", "http://127.0.0.1:%d/" % port, "--json"],
                env={**os.environ, "FAKE_VERSION": version, "FAKE_CGROUP": str(cg),
                     "FAKE_WINDOWS": json.dumps(windows), "FAKE_RATES": json.dumps(rates),
                     "FAKE_STOPPED": stopped, "FAKE_WINDOW_SEC": str(window_sec),
                     **({"FAKE_NO_REPORT": "1"} if no_report else {})},
                capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout), r.stderr

    def test_every_window_is_a_record_with_the_servers_side(self):
        d, err = self.run_churn()
        recs = d["steps"]
        self.assertEqual([(s["step"], s["pass"]) for s in recs],
                         [(1, True), (2, True), (3, False), (3, True), (4, True), (5, False), (5, False)])
        self.assertEqual(recs[0], dict(recs[0], rate=636, rps=round(636 * 46 / 0.6), tpl_p99_us=[500, 900],
                                       connect_p99_us=80, reconnects=1, fail=None))
        self.assertEqual(recs[2]["fail"], "p99")
        for s in recs:
            # 0.5 s of CPU over a window of ~0.4 s
            self.assertTrue(40 < s["cpu_pct"] < 200, s)
            # the stand-in's spinning thread, read from /proc
            self.assertTrue(5 < s["busiest_pct"] <= 110, s)
        self.assertIn("gcannon: step 3 window closed", err)
        self.assertIn("[churn] step 3 window: server CPU", err)
        # the timeline's lines pass through and are not marks
        self.assertIn("gcannon: 5.0s, step 1: 28620 open", err)
        self.assertIn("\ufffd", err)

    def test_what_the_row_is_ranked_on(self):
        d, err = self.run_churn()
        self.assertEqual((d["steps_held"], d["steps_total"], d["stopped"], d["get_p99_us"]), (4, 5, "p99", 800))
        # the last window that passed, step 4's, with its memory as it closed
        self.assertEqual((d["last"]["step"], d["last"]["mem_mib"]), (4, 204.0))
        self.assertEqual((d["last"]["p50_us"], d["last"]["p99_us"], d["last"]["p999_us"]), (100, 1200, 1700))
        self.assertEqual(d["status"]["2xx"], (636 + 1589 + 5084 * 2) * 46)
        self.assertTrue(d["line"].startswith("held 4/5 steps (stopped: p99) | hold: GET p99 800.0us, busiest thread "),
                        d["line"])
        self.assertIn("[churn] " + d["line"], err)
        for gone in ("gcannon", "server_cpus", "max_rate"):
            self.assertNotIn(gone, d)

    def test_a_window_whose_marks_were_lost_has_no_figures_of_the_server(self):
        windows = [list(w) for w in WINDOWS]
        windows[3][4] = False   # step 3's second window: no marks
        d, _err = self.run_churn(windows=windows)
        self.assertEqual((d["steps"][3]["cpu_pct"], d["steps"][3]["busiest_pct"]), (None, None))
        self.assertIsNotNone(d["steps"][4]["cpu_pct"])

    def test_no_step_held_is_a_result(self):
        # gcannon exits 1, and still reports
        d, _err = self.run_churn(windows=[[1, 636, False, 9000, True], [1, 636, False, 9000, True]])
        self.assertEqual((d["steps_held"], d["last"], d["get_p99_us"]), (0, None, None))
        self.assertIn("| last held: none |", d["line"])

    def test_no_run(self):
        cases = [
            (dict(version="0.16.1"), "needs gcannon >= 0.17.0"),
            (dict(windows=WINDOWS[:2], stopped="interrupted"), "stopped before the plan ended"),
            (dict(windows=WINDOWS[:2], no_report=True), "exited 143 without a JSON report"),
            # the last window passed, two steps short of the plan: cut off
            (dict(windows=WINDOWS[:2], stopped="end"), "cut off"),
            (dict(windows=[[1, 636, True, 500, False], [2, 1589, False, 600, False]]), "none of their marks"),
        ]
        for kw, why in cases:
            with self.subTest(why=why):
                d, _err = self.run_churn(**kw)
                self.assertIn(why, d.get("churn_error", ""))
                self.assertNotIn("steps", d)

    def test_no_listener_on_an_address(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        d, _err = self.run_churn(probe="127.0.0.1", port=port)
        self.assertIn("no listener reachable on 127.0.0.1:%d" % port, d["churn_error"])
        self.assertIn("0.0.0.0", d["churn_error"])


# ── The row ──────────────────────────────────────────────────────────────────

def function(path, name):
    # to the first line that is a lone "}" and not the end of a heredoc's JSON
    return re.search(rf"^{name}\(\) \{{\n.*?^\}}\n(?!EOF)", (ROOT / path).read_text(),
                     re.MULTILINE | re.DOTALL)[0]


ROW = '''
set -euo pipefail
source "$1"
source "$2"
source "$3"
parse_profile() { PROF_ENDPOINT=churn; PROF_PIPELINE=1; PROF_CPU=0-31,64-95; PROF_REQ=0; PROF_CONNS=524288; }
banner() { :; }
info() { echo "[info] $*"; }
warn() { echo "[warn] $*"; }
framework_start() { echo STARTED; }
framework_wait_ready() { return 0; }
framework_stop() { echo STOPPED; }
held_conn_drain() { echo "DRAIN $1"; }
stats_start() { :; }
stats_stop() { :; }
cpu_acct_start() { :; }
cpu_acct_stop() { :; }
sleep() { echo "SLEEP $1"; }
cooldown() { echo "COOL $*"; }
gcannon_run() { echo "LOAD $1" >&2; printf '%s\\n' "$SUMMARY"; }
dump_benchmark_logs() { :; }
save_benchmark_logs() { :; }
FRAMEWORK=sample DISPLAY_NAME=sample LANGUAGE=Go CONTAINER_NAME=sample
RUNS=3 DURATION=5s SAVE_RESULTS=true THREADS=64 COOLDOWN_RUN=15 PORT=8080
STATS_AVG_CPU=1% STATS_PEAK_MEM=1MiB STATS_BREAKDOWN=""
RESULTS_DIR="$4"
REQUESTS_DIR=/req
declare -A BEST_M
'''


class RowTests(unittest.TestCase):
    def saved(self, summary):
        with tempfile.TemporaryDirectory() as tmp:
            script = (ROW + function("scripts/benchmark.sh", "run_one") + "\n"
                      + function("scripts/benchmark.sh", "save_result") + "\nrun_one churn 524288\n")
            r = subprocess.run(["bash", "-c", script, "test", str(ROOT / "scripts/lib/common.sh"),
                                str(ROOT / "scripts/lib/profiles.sh"), str(ADAPTER), tmp],
                               env={**os.environ, "SUMMARY": json.dumps(summary)},
                               capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r, json.loads((pathlib.Path(tmp) / "churn/524288/sample.json").read_text())

    def test_the_row_benchmark_sh_saves(self):
        r, row = self.saved(SUMMARY)
        # one run, between two waits for the host to close the last fleet
        self.assertEqual(r.stderr.count("LOAD --churn--"), 1)
        self.assertIn("[run 1/1]", r.stdout)
        self.assertEqual([l for l in r.stdout.splitlines() if l.startswith("DRAIN")],
                         ["DRAIN before run 1", "DRAIN after run 1"])
        self.assertNotIn("COOL", r.stdout)
        self.assertIn("=== Best: 235103 req/s (CPU: 4100.0%, Mem: 1234.5MiB) ===", r.stdout)
        self.assertIn("=== Churn: " + SUMMARY["line"] + " ===", r.stdout)
        # the fixed-rate and held-connection lines are connections-1m's
        self.assertNotIn("=== Fixed-rate", r.stdout)
        self.assertNotIn("=== Connections", r.stdout)
        self.assertEqual((row["rps"], row["cpu"], row["memory"]), (235103, "4100.0%", "1234.5MiB"))
        self.assertEqual((row["p99_latency"], row["p50_latency"], row["p99_9_latency"]),
                         ("3400.0us", "120.0us", "9000.0us"))
        self.assertEqual((row["status_2xx"], row["reconnects"], row["duration"]), (50000000, 12, "30s"))
        self.assertEqual((row["churn_steps_held"], row["churn_steps_total"]), (8, 9))
        self.assertEqual((row["churn_get_p99_us"], row["churn_stopped"]), (1234, "p99"))
        self.assertNotIn("churn_max_rate", row)
        self.assertEqual(row["churn_steps"], SUMMARY["steps"])
        self.assertEqual(row["connections"], 524288)

    def test_without_the_windows_readings_the_row_has_no_cpu_or_memory(self):
        # not the run's sampled figures, which span every step, the failing one too
        _r, row = self.saved(dict(SUMMARY, last=dict(SUMMARY["last"], cpu_pct=None, mem_mib=None)))
        self.assertEqual((row["cpu"], row["memory"]), ("", ""))

    def test_a_run_that_never_reached_the_hold_saves_a_null(self):
        _r, row = self.saved(dict(SUMMARY, steps_held=2, get_p99_us=None))
        self.assertIsNone(row["churn_get_p99_us"])
        self.assertEqual(row["churn_steps_held"], 2)

    def test_the_profile_is_in_the_order_and_a_fleet_profile(self):
        r = subprocess.run(["bash", "-c", 'source "$1"; fail() { exit 3; }; parse_profile "${PROFILES[churn]}"; '
                            'echo "$PROF_CPU|$PROF_CONNS|$PROF_ENDPOINT|$(endpoint_tool churn)"; '
                            'fleet_profile churn && echo fleet; fleet_profile connections-1m && echo con1m-fleet; '
                            'fleet_profile baseline || echo plain; type held_conn_profile >/dev/null 2>&1 || echo gone; '
                            'echo "${PROFILE_ORDER[*]}"', "test", str(ROOT / "scripts/lib/profiles.sh")],
                           capture_output=True, text=True, check=True)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[:5], ["0-31,64-95|524288|churn|gcannon", "fleet", "con1m-fleet", "plain", "gone"])
        order = lines[5].split()
        self.assertLess(order.index("async"), order.index("churn"))
        self.assertEqual(order.index("churn") + 1, order.index("connections-1m"))


if __name__ == "__main__":
    unittest.main()
