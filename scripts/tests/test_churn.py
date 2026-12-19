"""The churn profile: its gcannon adapter (scripts/lib/tools/gcannon.sh) - the
arguments, the run under scripts/churn.py and its timeout, the parser - then
scripts/churn.py itself, against a stand-in gcannon that prints the session
mode's window marks and report while it moves a fake cgroup's counters and fake
/proc threads, and the row benchmark.sh saves from it.

Nothing listens and nothing is measured. The stand-in's report follows the shape
gcannon 0.17.0 was specified with; churn.py reads only the fields it needs."""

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

TEMPLATES = ",".join(str(ROOT / "requests/churn" / t)
                     for t in ("get.raw", "spin-medium.raw", "spin-heavy.raw", "spin-huge.raw"))
PLAN = ["--raw", TEMPLATES, "--session-rate", "636,1589,2542,3496,4449,5084,5084,5084,5720",
        "--session-mix", "80,15,4,1", "--session-requests", "1-9:20,10-24:20,25:15,26-99:25,100:15,101-200:5"]


def adapter(script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(ADAPTER)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


def keys(out):
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


# ── The adapter ──────────────────────────────────────────────────────────────

class AdapterTests(unittest.TestCase):
    def test_args(self):
        r = adapter('nproc() { echo 128; }\nPROF_CPU=0-31,64-95 PORT=8080 THREADS=64 REQUESTS_DIR=/req '
                    'gcannon_build_args churn 524288 1 5s 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        args = r.stdout.split("\n")
        # churn.py's own: the most sessions, the port, the addresses, the server's CPUs
        self.assertEqual(args[:7], ["--churn--", "524288", "8080", "32", "64", "--args--", "http://127.0.0.1:8080/"])
        line = " ".join(args)
        for want in ("--raw /req/churn/get.raw,/req/churn/spin-medium.raw,/req/churn/spin-heavy.raw,"
                     "/req/churn/spin-huge.raw",
                     "--session-rate 636,1589,2542,3496,4449,5084,5084,5084,5720",
                     "--session-mix 80,15,4,1",
                     "--session-requests 1-9:20,10-24:20,25:15,26-99:25,100:15,101-200:5",
                     "--think 10ms:50,2s:50", "-c 524288", "-t 64", "-d 30s", "--settle 60s",
                     "--ramp-p99 1s", "--ramp-tries 2", "--addr-span 32", "--seed 20261219", "--json"):
            self.assertIn(want, line)
        for no in (" -p ", " -r ", "--rate "):
            self.assertNotIn(no, line)

    def test_the_plan_is_set_from_the_environment(self):
        r = adapter('nproc() { echo 128; }\nPROF_CPU=0-31,64-95 PORT=8080 THREADS=1 REQUESTS_DIR=/req '
                    'gcannon_build_args churn 512 1 5s 0',
                    CHURN_RATES="20,40", CHURN_SETTLE="3", CHURN_WINDOW="3", CHURN_ADDR_SPAN="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        line = " ".join(r.stdout.split("\n"))
        for want in ("--churn-- 512 8080 1 64", "--session-rate 20,40", "-d 3s", "--settle 3s",
                     "--addr-span 1", "-t 1", "-c 512"):
            self.assertIn(want, line)

    def test_the_server_cpus_on_a_box_too_small_for_its_cpuset(self):
        # framework_start gives the server every CPU then
        r = adapter('nproc() { echo 32; }\nPROF_CPU=0-31,64-95 _server_cpu_count')
        self.assertEqual(r.stdout.strip(), "32")
        r = adapter('nproc() { echo 128; }\nPROF_CPU=0-15,64-79,100 _server_cpu_count')
        self.assertEqual(r.stdout.strip(), "33")

    def test_the_timeout_covers_every_step_at_its_longest(self):
        # 9 steps x (60 s settling + 2 windows of 30 s) + 300 s
        self.assertEqual(adapter("_churn_timeout").stdout.strip(), "1380")
        self.assertEqual(adapter("_churn_timeout", CHURN_RATES="20,40", CHURN_SETTLE="3",
                                 CHURN_WINDOW="3").stdout.strip(), "318")

    def test_the_run_goes_under_churn_py_on_gcannons_cpus(self):
        script = ('timeout() { echo "$@"; }\n_cgroup_cpu_path() { printf /cg/cpu.stat; }\n'
                  'GCANNON_MODE=native GCANNON_CPUS=64-127 GCANNON=gcannon SCRIPT_DIR=/s CONTAINER_NAME=srv\n'
                  'gcannon_run --churn-- 524288 8080 32 64 --args-- http://127.0.0.1:8080/ -c 524288\n')
        r = adapter(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(),
                         "-k 60 1380 taskset -c 64-127 python3 /s/churn.py --conns 524288 --port 8080 --server-cpus 64 "
                         "--probe 127.0.0.2,127.0.0.32 --cpu-stat /cg/cpu.stat -- taskset -c 64-127 env "
                         "LD_LIBRARY_PATH=/usr/lib gcannon --args-- http://127.0.0.1:8080/ -c 524288")

    def test_one_address_has_nothing_to_probe(self):
        script = ('timeout() { echo "$@"; }\n_cgroup_cpu_path() { return 1; }\n'
                  'GCANNON_MODE=native GCANNON_CPUS=0 GCANNON=gcannon SCRIPT_DIR=/s CONTAINER_NAME=srv\n'
                  'gcannon_run --churn-- 512 8080 1 2 --args-- http://127.0.0.1:8080/\n')
        out = adapter(script).stdout
        self.assertNotIn("--probe", out)
        self.assertNotIn("--cpu-stat", out)


SUMMARY = {
    "steps_held": 8, "steps_total": 9, "stopped": "p99", "get_p99_us": 1234, "max_rate": 5084,
    "hold": {"rate": 5084, "load_pct": 80.0, "get_p99_us": 1234, "hot_share": 0.31, "busiest_pct": 100.0},
    "last": {"step": 8, "retry": False, "rate": 5084, "load_pct": 80.0, "open": 236000, "rps": 235103,
             "p50_us": 120, "p99_us": 3400, "p999_us": 9000, "get_p99_us": 1234,
             "p99_us_by_template": [1234, 3000, 9000, 40000], "connect_p99_us": 90, "reconnects": 0,
             "dropped": 0, "errors": 0, "pass": True, "fail": None, "cpu_pct": 4100.0, "mem_mib": 1234.5,
             "busiest_pct": 100.0, "hot_share": 0.31},
    "status": {"2xx": 50000000, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0},
    "reconnects": 12, "window_sec": 30, "server_cpus": 64,
    "line": "held 8/9 steps (stopped: p99) | hold 5084/s, 80% of 64 CPUs: GET p99 1234.0us, hot 0.31, "
            "busiest thread 100.0% | top held 5084/s, 80%: 235103 req/s, p99 3400.0us, CPU 4100.0% | reconnects 12",
    "steps": [{"step": 1, "rate": 636, "pass": True}, {"step": 9, "rate": 5720, "pass": False, "fail": "p99"}],
    "gcannon": {"version": "0.17.0"},
}


class ParseTests(unittest.TestCase):
    def test_parse(self):
        r = adapter('gcannon_parse churn "$OUT"', OUT=json.dumps(SUMMARY, indent=1))
        self.assertEqual(r.returncode, 0, r.stderr)
        k = keys(r.stdout)
        self.assertEqual(k["rps"], "235103")
        self.assertEqual((k["p50_lat"], k["p99_lat"], k["p999_lat"]), ("120.0us", "3400.0us", "9000.0us"))
        self.assertEqual((k["status_2xx"], k["status_4xx"], k["reconnects"]), ("50000000", "0", "12"))
        self.assertEqual(k["duration"], "30s")
        # the last window held: its CPU and memory replace the run's sampled ones
        self.assertEqual((k["cpu_pct_window"], k["server_mem_mib"]), ("4100.0", "1234.5"))
        self.assertEqual((k["churn_steps_held"], k["churn_steps_total"]), ("8", "9"))
        self.assertEqual((k["churn_get_p99_us"], k["churn_max_rate"], k["churn_stopped"]), ("1234", "5084", "p99"))
        self.assertEqual(json.loads(k["churn_steps"]), SUMMARY["steps"])
        self.assertEqual(k["churn_summary"], SUMMARY["line"])

    def test_a_run_that_never_reached_the_hold(self):
        d = dict(SUMMARY, steps_held=0, get_p99_us=None, max_rate=0, last=None, status={})
        k = keys(adapter('gcannon_parse churn "$OUT"', OUT=json.dumps(d)).stdout)
        self.assertEqual((k["rps"], k["churn_steps_held"], k["churn_get_p99_us"]), ("0", "0", "null"))
        self.assertNotIn("cpu_pct_window", k)

    def test_no_run_is_a_failed_run(self):
        r = adapter('gcannon_parse churn "$OUT"',
                    OUT=json.dumps({"churn_error": "churn needs gcannon >= 0.17.0 (session mode: --session-rate)"}))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("needs gcannon >= 0.17.0", r.stderr)
        self.assertNotIn("rps=", r.stdout)
        r = adapter('gcannon_parse churn "$OUT"', OUT="Traceback (most recent call last): ...")
        self.assertNotEqual(r.returncode, 0)


# ── The plan and the thread figures ──────────────────────────────────────────

class PlanTests(unittest.TestCase):
    def test_a_session_costs_ten_milliseconds_of_cpu(self):
        # 46.3 requests x (15% x 250 + 4% x 2,000 + 1% x 10,000 us)
        self.assertAlmostEqual(churn.mean_requests("1-9:20,10-24:20,25:15,26-99:25,100:15,101-200:5"), 46.3)
        self.assertAlmostEqual(churn.plan_cost_us(PLAN), 46.3 * 217.5)
        spins = [churn.template_spin_us(p) for p in TEMPLATES.split(",")]
        self.assertEqual(spins, [0.0, 250.0, 2000.0, 10000.0])

    def test_the_steps_are_shares_of_the_servers_cpus(self):
        loads = [churn.record({"rate": r}, {}, churn.plan_cost_us(PLAN), 64)["load_pct"]
                 for r in churn.plan_rates(PLAN)]
        self.assertEqual(loads, [10.0, 25.0, 40.0, 55.0, 70.0, 80.0, 80.0, 80.0, 90.0])

    def test_the_hold_is_the_rate_the_plan_repeats(self):
        self.assertEqual(churn.hold_steps(churn.plan_rates(PLAN)), {6, 7, 8})
        # none repeated: the top of the plan
        self.assertEqual(churn.hold_steps([20, 40]), {2})
        self.assertEqual(churn.hold_steps([]), set())


class ThreadFigureTests(unittest.TestCase):
    def test_busiest_and_hot_over_the_busiest_k(self):
        s = 1_000_000_000
        # four threads over a 10 s window: one flat out, one hot half the time,
        # one level at 60%, one idle
        shares = {1: [1.0] * 10, 2: [1.0] * 5 + [0.2] * 5, 3: [0.6] * 10, 4: [0.0] * 10}
        busy = {t: int(sum(v) * s) for t, v in shares.items()}
        seen = {t: 10 * s for t in shares}
        busiest, hot = churn.thread_figures(busy, seen, shares, k=2)
        self.assertAlmostEqual(busiest, 100.0)
        self.assertAlmostEqual(hot, 15 / 20)   # threads 1 and 2
        busiest, hot = churn.thread_figures(busy, seen, shares, k=4)
        self.assertAlmostEqual(hot, 15 / 40)
        # level threads, as work stealing leaves them
        level = {t: [0.8] * 10 for t in range(8)}
        busiest, hot = churn.thread_figures({t: 8 * s for t in level}, {t: 10 * s for t in level}, level, k=8)
        self.assertAlmostEqual(busiest, 80.0)
        self.assertEqual(hot, 0.0)

    def test_nothing_read_is_no_figure(self):
        self.assertEqual(churn.thread_figures({}, {}, {}, k=64), (None, None))

    def test_the_sampler_reads_every_thread_of_the_cgroup(self):
        # threads in the cgroup and in one below it; one has schedstat, the
        # other only /proc/<tid>/stat (utime + stime)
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
            tick = churn.CLK_TCK
            (proc / "102" / "stat").write_text("102 (a (b) c) S 1 1 1 0 -1 0 0 0 0 0 %d %d 0 0\n" % (3 * tick, tick))
            self.assertEqual(churn.thread_cpu_ns(101, str(proc)), 5_000_000_000)
            self.assertEqual(churn.thread_cpu_ns(102, str(proc)), 4_000_000_000)
            self.assertIsNone(churn.thread_cpu_ns(103, str(proc)))


# ── churn.py, with a stand-in gcannon ────────────────────────────────────────

FAKE = textwrap.dedent('''\
    #!/usr/bin/env python3
    import json, os, sys, threading, time
    if "--version" in sys.argv:
        print("gcannon " + os.environ["FAKE_VERSION"])
        sys.exit(0)
    cg, proc = os.environ["FAKE_CGROUP"], os.environ["FAKE_PROC"]
    t0 = time.monotonic()
    def threads():
        # 101 runs flat out (twice a CPU: a margin for the writes' lag on a busy
        # machine), 102 at 30%, read from /proc/<tid>/stat
        tick = os.sysconf("SC_CLK_TCK")
        while True:
            e = time.monotonic() - t0
            with open(os.path.join(proc, "101", "schedstat"), "w") as f:
                f.write("%d 0 0\\n" % int(e * 2e9 + 1))
            with open(os.path.join(proc, "102", "stat"), "w") as f:
                f.write("102 (srv) S 1 1 1 0 -1 0 0 0 0 0 %d 0 0 0\\n" % int(e * 0.3 * tick))
            time.sleep(0.002)
    threading.Thread(target=threads, daemon=True).start()
    def counters(cpu, current):
        open(os.path.join(cg, "cpu.stat"), "w").write("usage_usec %d\\nuser_usec 0\\n" % cpu)
        open(os.path.join(cg, "memory.current"), "w").write("%d\\n" % current)
        open(os.path.join(cg, "memory.stat"), "w").write("anon 0\\ninactive_file %d\\n" % (1 << 20))
    windows = json.loads(os.environ["FAKE_WINDOWS"])   # [step, rate, pass, GET p99] in the order measured
    steps, seen = [], set()
    for i, (step, rate, ok, get_p99) in enumerate(windows, 1):
        counters(i * 10_000_000, (100 + i) << 20)
        sys.stderr.write("gcannon: step %d %s, %d sessions/s\\n" % (step, "window open" if step in seen else "begins", rate))
        if step not in seen:
            sys.stderr.write("gcannon: step %d window open, %d sessions/s\\n" % (step, rate))
        sys.stderr.flush()
        time.sleep(float(os.environ["FAKE_WINDOW_SEC"]))
        counters(i * 10_000_000 + 500_000, (200 + i) << 20)
        sys.stderr.write("gcannon: step %d window closed\\n" % step); sys.stderr.flush()
        time.sleep(0.05)
        steps.append({"step": step, "rate": rate, "retry": step in seen, "elapsed_sec": 0.6, "arrivals": rate,
                      "dropped": 0, "completed": rate, "failed": 0, "open": rate * 46, "open_max": rate * 47,
                      "requests": rate * 46, "responses": rate * 46, "rps": rate * 46.3,
                      "latency_us": {"p50": 100, "p90": 200, "p99": 400 + get_p99, "p999": 900 + get_p99},
                      "connect_us": {"p50": 30, "p99": 80},
                      "per_template": [{"responses": 1, "latency_us": {"p50": 90, "p99": get_p99, "p999": get_p99}},
                                       {"responses": 1, "latency_us": {"p50": 400, "p99": 900, "p999": 1000}}],
                      "reconnects": 1, "retried": 0, "errors": {"connect": 0, "read": 0, "timeout": 0},
                      "status": {"2xx": rate * 46 - (0 if ok else 3), "3xx": 0, "4xx": 0 if ok else 3, "5xx": 0, "other": 0},
                      "pass": ok, "fail": None if ok else "p99", "unknown_field": [1, 2]})
        seen.add(step)
    rates = json.loads(os.environ["FAKE_RATES"])
    print(json.dumps({"version": os.environ["FAKE_VERSION"], "something_new": {"x": 1},
                      "sessions": {"rates": rates, "settle_sec": 0, "window_sec": 1, "stopped": os.environ["FAKE_STOPPED"],
                                   "max_rate": 0, "best": 0, "steps": steps, "timeline": []}}))
    ''')

# A plan of five steps whose fourth repeats the third's rate (the hold): the
# third fails its first window and passes the second, the fifth fails both
RATES = [636, 1589, 5084, 5084, 5720]
WINDOWS = [[1, 636, True, 500], [2, 1589, True, 600], [3, 5084, False, 9000], [3, 5084, True, 700],
           [4, 5084, True, 800], [5, 5720, False, 2_000_000], [5, 5720, False, 1_900_000]]


class ChurnRunTests(unittest.TestCase):
    def run_churn(self, windows=WINDOWS, rates=RATES, version="0.17.0", stopped="p99", probe="",
                  port=8080, window_sec=0.6):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            fake = tmp / "gcannon"
            fake.write_text(FAKE)
            fake.chmod(0o755)
            cg, proc = tmp / "cg", tmp / "proc"
            (cg / "sub").mkdir(parents=True)
            (cg / "cpu.stat").write_text("usage_usec 0\n")
            (cg / "cgroup.threads").write_text("101\n")
            (cg / "sub" / "cgroup.threads").write_text("102\n")
            (proc / "101").mkdir(parents=True)
            (proc / "102").mkdir(parents=True)
            gargs = ["http://127.0.0.1:%d/" % port, *PLAN[:2], "--session-rate", ",".join(map(str, rates)),
                     *PLAN[4:], "-c", "512", "-t", "1", "-d", "1s", "--json"]
            r = subprocess.run(
                [sys.executable, str(CHURN), "--conns", "512", "--port", str(port), "--server-cpus", "64",
                 "--cpu-stat", str(cg / "cpu.stat"), "--interval", "0.2", "--proc", str(proc),
                 *(["--probe", probe] if probe else []),
                 "--", sys.executable, str(fake), "--args--", *gargs],
                env={**os.environ, "FAKE_VERSION": version, "FAKE_CGROUP": str(cg), "FAKE_PROC": str(proc),
                     "FAKE_WINDOWS": json.dumps(windows), "FAKE_RATES": json.dumps(rates),
                     "FAKE_STOPPED": stopped, "FAKE_WINDOW_SEC": str(window_sec)},
                capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout), r.stderr

    def test_every_window_is_a_record_with_the_servers_side(self):
        d, err = self.run_churn()
        recs = d["steps"]
        self.assertEqual([(s["step"], s["retry"], s["pass"]) for s in recs],
                         [(1, False, True), (2, False, True), (3, False, False), (3, True, True),
                          (4, False, True), (5, False, False), (5, True, False)])
        first = recs[0]
        self.assertEqual((first["rate"], first["load_pct"], first["open"], first["rps"]), (636, 10.0, 29256, 29447))
        self.assertEqual((first["p50_us"], first["p99_us"], first["p999_us"]), (100, 900, 1400))
        self.assertEqual((first["get_p99_us"], first["p99_us_by_template"], first["connect_p99_us"]),
                         (500, [500, 900], 80))
        self.assertEqual((first["reconnects"], first["dropped"], first["errors"]), (1, 0, 0))
        self.assertEqual(recs[2]["fail"], "p99")
        self.assertEqual([s["load_pct"] for s in recs], [10.0, 25.0, 80.0, 80.0, 80.0, 90.0, 90.0])
        for i, s in enumerate(recs, 1):
            # memory as the window closed, less the inactive file cache
            self.assertEqual(s["mem_mib"], 200 + i - 1)
            # 0.5 s of CPU over a window of ~0.6 s
            self.assertTrue(40 < s["cpu_pct"] < 120, s)
            # the flat-out thread, and the share of the two threads' samples it ran hot
            self.assertTrue(150 <= s["busiest_pct"] <= 260, s)
            self.assertTrue(0.4 <= s["hot_share"] <= 0.6, s)
        self.assertIn("gcannon: step 3 window closed", err)
        self.assertIn("[churn] step 3 window: server CPU", err)

    def test_what_the_row_is_ranked_on(self):
        d, err = self.run_churn()
        self.assertEqual((d["steps_held"], d["steps_total"], d["stopped"]), (4, 5, "p99"))
        # the hold is steps 3 and 4: the worst GET p99 of their windows that passed
        self.assertEqual(d["get_p99_us"], 800)
        self.assertEqual(d["hold"]["rate"], 5084)
        self.assertEqual(d["hold"]["load_pct"], 80.0)
        # the last window that passed, step 4's
        self.assertEqual((d["last"]["step"], d["max_rate"]), (4, 5084))
        # the windows that passed: 2xx and reconnects of five
        self.assertEqual(d["status"]["2xx"], (636 + 1589 + 5084 * 2) * 46)
        self.assertEqual(d["status"]["4xx"], 0)
        self.assertEqual(d["reconnects"], 4)
        self.assertTrue(d["line"].startswith("held 4/5 steps (stopped: p99) | hold 5084/s, 80% of 64 CPUs: "
                                             "GET p99 800.0us, hot "), d["line"])
        self.assertIn("| top held 5084/s, 80%: 235389 req/s, p99 1200.0us, CPU ", d["line"])
        self.assertIn("[churn] " + d["line"], err)
        self.assertEqual(d["gcannon"]["something_new"], {"x": 1})

    def test_a_run_that_never_reaches_the_hold(self):
        d, _err = self.run_churn(windows=[[1, 636, True, 500], [2, 1589, False, 9000], [2, 1589, False, 9000]])
        self.assertEqual((d["steps_held"], d["get_p99_us"], d["max_rate"]), (1, None, 636))
        self.assertIn("hold 5084/s, 80% of 64 CPUs: not reached | top held 636/s, 10%", d["line"])

    def test_a_first_step_that_fails_is_a_result_with_nothing_held(self):
        d, _err = self.run_churn(windows=[[1, 636, False, 9000], [1, 636, False, 9000]])
        self.assertEqual((d["steps_held"], d["last"], d["max_rate"]), (0, None, 0))
        self.assertIn("top held none", d["line"])

    def test_an_older_gcannon_runs_nothing(self):
        d, err = self.run_churn(version="0.16.1")
        self.assertIn("needs gcannon >= 0.17.0", d["churn_error"])
        self.assertNotIn("steps", d)
        self.assertNotIn("gcannon: step", err)

    def test_a_run_stopped_from_outside_is_not_a_result(self):
        d, _err = self.run_churn(windows=WINDOWS[:2], stopped="interrupted")
        self.assertIn("stopped before the plan ended", d["churn_error"])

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
    def test_the_row_benchmark_sh_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = (ROW + function("scripts/benchmark.sh", "run_one") + "\n"
                      + function("scripts/benchmark.sh", "save_result") + "\nrun_one churn 524288\n")
            r = subprocess.run(["bash", "-c", script, "test", str(ROOT / "scripts/lib/common.sh"),
                                str(ROOT / "scripts/lib/profiles.sh"), str(ADAPTER), tmp],
                               env={**os.environ, "SUMMARY": json.dumps(SUMMARY)},
                               capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            row = json.loads((pathlib.Path(tmp) / "churn/524288/sample.json").read_text())
        # one run, between two waits for the host to close the last fleet
        self.assertEqual(r.stderr.count("LOAD --churn--"), 1)
        self.assertIn("[run 1/1]", r.stdout)
        self.assertEqual([l for l in r.stdout.splitlines() if l.startswith("DRAIN")],
                         ["DRAIN before run 1", "DRAIN after run 1"])
        self.assertNotIn("COOL", r.stdout)
        self.assertIn("=== Best: 235103 req/s (CPU: 4100.0%, Mem: 1234.5MiB) ===", r.stdout)
        self.assertIn("=== Churn: " + SUMMARY["line"] + " ===", r.stdout)
        # the fixed-rate and held-connection lines are other profiles'
        self.assertNotIn("=== Fixed-rate", r.stdout)
        self.assertNotIn("=== Connections", r.stdout)
        self.assertEqual((row["rps"], row["cpu"], row["memory"]), (235103, "4100.0%", "1234.5MiB"))
        self.assertEqual((row["p99_latency"], row["p50_latency"], row["p99_9_latency"]),
                         ("3400.0us", "120.0us", "9000.0us"))
        self.assertEqual((row["status_2xx"], row["reconnects"], row["duration"]), (50000000, 12, "30s"))
        self.assertEqual((row["churn_steps_held"], row["churn_steps_total"]), (8, 9))
        self.assertEqual((row["churn_get_p99_us"], row["churn_max_rate"], row["churn_stopped"]), (1234, 5084, "p99"))
        self.assertEqual(row["churn_steps"], SUMMARY["steps"])
        self.assertEqual(row["connections"], 524288)

    def test_a_run_that_never_reached_the_hold_saves_a_null(self):
        d = dict(SUMMARY, steps_held=2, get_p99_us=None)
        with tempfile.TemporaryDirectory() as tmp:
            script = (ROW + function("scripts/benchmark.sh", "run_one") + "\n"
                      + function("scripts/benchmark.sh", "save_result") + "\nrun_one churn 524288\n")
            r = subprocess.run(["bash", "-c", script, "test", str(ROOT / "scripts/lib/common.sh"),
                                str(ROOT / "scripts/lib/profiles.sh"), str(ADAPTER), tmp],
                               env={**os.environ, "SUMMARY": json.dumps(d)},
                               capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            row = json.loads((pathlib.Path(tmp) / "churn/524288/sample.json").read_text())
        self.assertIsNone(row["churn_get_p99_us"])
        self.assertEqual(row["churn_steps_held"], 2)

    def test_the_profile_is_in_the_order_and_a_fleet_profile(self):
        r = subprocess.run(["bash", "-c", 'source "$1"; fail() { exit 3; }; parse_profile "${PROFILES[churn]}"; '
                            'echo "$PROF_CPU|$PROF_CONNS|$PROF_ENDPOINT|$(endpoint_tool churn)"; '
                            'fleet_profile churn && echo fleet; held_conn_profile churn || echo not-held; '
                            'fleet_profile connections-1m && echo con1m-fleet; fleet_profile baseline || echo plain; '
                            'echo "${PROFILE_ORDER[*]}"', "test", str(ROOT / "scripts/lib/profiles.sh")],
                           capture_output=True, text=True, check=True)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[:5], ["0-31,64-95|524288|churn|gcannon", "fleet", "not-held", "con1m-fleet", "plain"])
        order = lines[5].split()
        self.assertLess(order.index("async"), order.index("churn"))
        self.assertEqual(order.index("churn") + 1, order.index("connections-1m"))


if __name__ == "__main__":
    unittest.main()
