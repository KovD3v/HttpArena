"""The uneven-cost profile's gcannon adapter (scripts/lib/tools/gcannon.sh): the
arguments it builds, and the parser of gcannon's --json report with its
skew.cost block. What it shares with uneven-con (the longer timeout, the CPU
wrapper, window_cpu.py) is tested in test_uneven_con.py."""

import os
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "scripts/lib/tools/gcannon.sh"
SPIN_RAW = ROOT / "requests/uneven-cost-spin.raw"

# gcannon --skew-cost --json against a server with 8 unpinned workers that
# balance on request counts: the second request fell behind on the two CPUs
REPORT = """{
  "version": "0.14.0",
  "target": "127.0.0.1:8080/",
  "mode": "http",
  "connections": 4800,
  "threads": 4,
  "pipeline_depth": 1,
  "duration_sec": 5,
  "elapsed_sec": 5.000,
  "requests": 166870,
  "responses": 166865,
  "rps": 33370.14,
  "bandwidth_bps": 3410000.00,
  "bytes_read": 17050000,
  "latency_us": {"avg": 621860, "p50": 17, "p90": 900000, "p99": 4484700, "p999": 4698100, "samples": 166865},
  "status": {"2xx": 166865, "3xx": 0, "4xx": 0, "5xx": 0, "other": 0},
  "errors": {"connect": 0, "read": 0, "timeout": 0},
  "reconnects": 0,
  "per_template": [
    {"responses": 153838, "2xx": 153838, "latency_us": {"avg": 300000, "p50": 17, "p99": 4404100, "p999": 4646000}},
    {"responses": 13027, "2xx": 13027, "latency_us": {"avg": 3400000, "p50": 3472700, "p99": 4649500, "p999": 4861200}}
  ],
  "rate": {
    "target": 38400,
    "achieved": 33370.14,
    "ratio": 0.8690,
    "paced_sends": 166870,
    "late": 30000,
    "max_lag_us": 4700000
  },
  "connections_active": 4800,
  "skew": {"keep": 2, "active": 600, "settle_sec": 5, "looks": 16, "server_cpus": "16-23", "agreement": 1.0000, "cpus": 8, "cpus_quiet": 0, "connections": 4800, "connections_quiet": 0, "connections_unplaced": 8, "quiet_closed_by_server": 0, "busy_closed_by_server": 0,
    "even": {"sec": 5.000, "rps": 38403.10, "p50_us": 93, "p99_us": 2509}, "ratio": 0.8690,
    "cost": {"cpus_switched": 2, "connections_switched": 600,
      "even": [{"responses": 168008, "ratio": 1.0001, "p50_us": 93, "p99_us": 2377, "p999_us": 2997}, {"responses": 24002, "ratio": 1.0001, "p50_us": 793, "p99_us": 2973, "p999_us": 3679}],
      "skewed": [{"responses": 153838, "ratio": 0.9156, "p50_us": 17, "p99_us": 4404100, "p999_us": 4646000}, {"responses": 13027, "ratio": 0.5427, "p50_us": 3472700, "p99_us": 4649500, "p999_us": 4861200}]}},
  "server_cpu": {"even": {"usec": 20000000, "sec": 5.0}, "skewed": {"usec": 11800000, "sec": 5.0}}
}"""


def adapter(script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(ADAPTER)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


def keys(out):
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


class UnevenCostTests(unittest.TestCase):
    def test_args(self):
        r = adapter('nproc() { echo 128; }\nPROF_CPU=0-31,64-95 PORT=8080 THREADS=64 REQUESTS_DIR=/req '
                    'gcannon_build_args uneven-cost 64000 1 5s 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        args = r.stdout.split("\n")
        self.assertEqual(args[0], "http://127.0.0.1:8080/")
        line = " ".join(args)
        # the GET on every connection but --skew-active's, which send /spin
        for want in ("--raw /req/get.raw,/req/uneven-cost-spin.raw", "--rate 256000", "--no-catch-up", "--skew-cost",
                     "-c 64000", "-t 64", "-d 10s", "-p 1", "--settle 5s", "--skew-keep 2",
                     "--skew-active 1024", "--skew-settle 60s", "--json", "--skew-cpus 0-31,64-95",
                     "--connect-limit 64", "--warmup-max 60s"):
            self.assertIn(want, line)
        self.assertNotIn(" -r ", line)

    def test_its_run_waits_longer(self):
        # uneven-con's limit with uneven-cost's 60 s wait before the second window, not 10 s
        script = ('timeout() { echo "LIMIT $1"; }\nGCANNON_MODE=native GCANNON_CPUS=0 GCANNON=gcannon\n'
                  'gcannon_run http://localhost:8080 -c 8 --skew-keep 2 --skew-cost\n'
                  'gcannon_run http://localhost:8080 -c 8 --skew-keep 2\n')
        r = adapter(script)
        self.assertEqual(r.stdout.split(), ["LIMIT", "205", "LIMIT", "155"], r.stderr)

    def test_uneven_con_takes_none_of_it(self):
        r = adapter('nproc() { echo 128; }\nPROF_CPU=0-31,64-95 PORT=8080 THREADS=64 REQUESTS_DIR=/req '
                    'gcannon_build_args uneven-con 64000 1 5s 0')
        self.assertEqual(r.returncode, 0, r.stderr)
        for unwanted in ("--raw", "--rate", "--no-catch-up", "--skew-cost"):
            self.assertNotIn(unwanted, r.stdout)
        self.assertIn("--skew-settle\n10s", r.stdout)

    def test_a_warm_up_round_goes_first(self):
        # one round of the same load, not kept, so a JIT or a GC heap is measured warm
        text = (ROOT / "scripts/lib/profiles.sh").read_text()
        block = text[text.index("declare -A PROFILE_WARMUP=("):]
        self.assertIn("[uneven-cost]=1", block[:block.index(")")])

    def test_the_spin_request(self):
        self.assertEqual(SPIN_RAW.read_bytes(), b"GET /spin/5000 HTTP/1.1\r\nHost: localhost:8080\r\n\r\n")

    def test_parse(self):
        r = adapter('gcannon_parse uneven-cost "$REPORT"', REPORT=REPORT)
        self.assertEqual(r.returncode, 0, r.stderr)
        k = keys(r.stdout)
        # the skewed window, all requests
        self.assertEqual((k["rps"], k["p99_lat"]), ("33370", "4484700.0us"))
        self.assertEqual((k["target_rate"], k["rate_ratio"]), ("38400", "0.8690"))
        self.assertEqual((k["even_rps"], k["skew_ratio"]), ("38403", "0.8690"))
        # what took /spin, and nothing quiet
        self.assertEqual((k["skew_cpus_switched"], k["skew_connections_switched"]), ("2", "600"))
        self.assertEqual((k["skew_cpus_quiet"], k["skew_connections_quiet"]), ("0", "0"))
        # each request, both windows
        self.assertEqual((k["spin_ratio"], k["spin_p99_lat"]), ("0.5427", "4649500.0us"))
        self.assertEqual((k["even_spin_ratio"], k["even_spin_p99_lat"]), ("1.0001", "2973.0us"))
        self.assertEqual((k["get_ratio"], k["get_p99_lat"]), ("0.9156", "4404100.0us"))
        self.assertEqual(k["even_get_p99_lat"], "2377.0us")
        # the server's CPU over each window, from window_cpu.py
        self.assertEqual((k["cpu_usec_window"], k["cpu_pct_window"]), ("11800000", "236.0"))
        self.assertEqual(k["even_cpu_pct"], "400.0")

    def test_no_cost_block_is_a_failed_run(self):
        # what gcannon 0.13.2 prints: a skew block, but no cost in it
        old = REPORT.replace('"cost":', '"old_cost":')
        r = adapter('gcannon_parse uneven-cost "$OUT"', OUT=old)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("uneven-cost needs gcannon >= 0.16.1", r.stderr)
        self.assertNotIn("rps=", r.stdout)

    def test_uneven_con_parses_without_it(self):
        old = REPORT.replace('"cost":', '"old_cost":')
        r = adapter('gcannon_parse uneven-con "$OUT"', OUT=old)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("spin_ratio", r.stdout)


if __name__ == "__main__":
    unittest.main()
