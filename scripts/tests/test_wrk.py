import pathlib
import subprocess
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
# wrk 4.1.0 against json-tls, with and without --latency
WITH_LATENCY = """Running 2s test @ https://localhost:8081
  2 threads and 64 connections
  Thread Stats   Avg      Stdev     Max   +/- Stdev
    Latency     1.87ms  713.84us  12.62ms   79.42%
    Req/Sec    16.76k     5.29k   22.75k    77.50%
  Latency Distribution
     50%    1.66ms
     75%    2.35ms
     90%    2.77ms
     99%    4.13ms
  66660 requests in 2.00s, 231.65MB read
Requests/sec:  33301.59
Transfer/sec:    115.73MB
"""
WITHOUT_LATENCY = """Running 2s test @ https://localhost:8081
  2 threads and 64 connections
  Thread Stats   Avg      Stdev     Max   +/- Stdev
    Latency     2.22ms    1.64ms  62.56ms   97.04%
    Req/Sec    14.56k     3.42k   22.22k    80.00%
  57937 requests in 2.00s, 201.34MB read
Requests/sec:  28955.96
Transfer/sec:    100.63MB
"""


class WrkTests(unittest.TestCase):
    def run_wrk_sh(self, script):
        return subprocess.run(
            ["bash", "-c", 'source "$1"; ' + script, "test", str(ROOT / "scripts/lib/tools/wrk.sh")],
            text=True, capture_output=True, check=False,
        )

    def parse(self, output):
        result = subprocess.run(
            ["bash", "-c", 'source "$1"; output=$(cat); wrk_parse json-tls "$output"',
             "test", str(ROOT / "scripts/lib/tools/wrk.sh")],
            input=output, text=True, capture_output=True, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return dict(line.split("=", 1) for line in result.stdout.splitlines())

    def test_p99_is_the_percentile(self):
        metrics = self.parse(WITH_LATENCY)
        self.assertEqual(metrics["rps"], "33301")
        self.assertEqual(metrics["avg_lat"], "1.87ms")
        self.assertEqual(metrics["p99_lat"], "4.13ms")
        self.assertEqual(metrics["status_2xx"], "66660")

    def test_maximum_is_not_published_as_p99(self):
        metrics = self.parse(WITHOUT_LATENCY)
        self.assertEqual(metrics["avg_lat"], "2.22ms")
        self.assertEqual(metrics["p99_lat"], "")

    def test_tls_profiles_ask_for_the_distribution(self):
        for endpoint in ["json-tls", "static-tls"]:
            with self.subTest(endpoint=endpoint):
                result = self.run_wrk_sh(f'WRK=wrk THREADS=64 REQUESTS_DIR=/r H1TLS_PORT=8081 '
                                         f'wrk_build_args {endpoint} 4096 1 5s')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("--latency", result.stdout.splitlines())


if __name__ == "__main__":
    unittest.main()
