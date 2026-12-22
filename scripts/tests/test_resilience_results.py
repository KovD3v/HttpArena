"""scripts/resilience_results.py and resilience_comment.py on the attacks run
at a cut descriptor limit: fd-exhaustion is judged on recovery and CPU, not on
liveness; abort-storm on liveness like the others."""

import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("resilience_results", ROOT / "scripts/resilience_results.py")
results = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(results)


def raw(attack, **kw):
    """One attack's record as resilience.sh writes it."""
    r = {"attack": attack, "port": 8080, "oom_killed": False, "exit_code": 0, "running": True,
         "baseline_mem": 50 << 20, "peak_mem": 120 << 20, "mem_limit": "4g", "duration_s": 20,
         "recovery": "0.0", "liveness_ok": 2, "liveness_total": 20,
         "server_cpu_cores": 0.02, "client_cpu_cores": 0.4,
         "client": {"established": 4090, "reaped": 0, "connect_errors": 0, "unanswered": 4102}}
    r.update(kw)
    return r


class FdExhaustionTest(unittest.TestCase):
    def test_failed_liveness_alone_is_not_a_failure(self):
        self.assertEqual(results.classify(raw("fd-exhaustion")), ("survived", True))

    def test_spinning_at_the_limit_is_degraded(self):
        self.assertEqual(results.classify(raw("fd-exhaustion", server_cpu_cores=0.95)), ("degraded", True))

    def test_not_serving_again_is_hung(self):
        self.assertEqual(results.classify(raw("fd-exhaustion", recovery="dead")), ("hung", False))

    def test_a_crash_is_a_crash(self):
        self.assertEqual(results.classify(raw("fd-exhaustion", running=False, exit_code=139)), ("crashed", False))
        self.assertEqual(results.classify(raw("fd-exhaustion", running=False, exit_code=137)), ("oom-killed", False))

    def test_abort_storm_is_judged_on_liveness(self):
        self.assertEqual(results.classify(raw("abort-storm", recovery="dead")), ("hung", False))
        self.assertEqual(results.classify(raw("abort-storm", liveness_ok=20)), ("survived", True))
        self.assertEqual(results.classify(raw("abort-storm", running=False, exit_code=141)), ("crashed", False))

    def test_the_record_keeps_the_limit_and_the_unanswered(self):
        out = results.score_attack(raw("fd-exhaustion", nofile=4096))
        self.assertEqual(out["nofile"], 4096)
        self.assertEqual(out["client"]["unanswered"], 4102)
        self.assertEqual(out["resource"], "descriptors")
        self.assertNotIn("nofile", results.score_attack(raw("slow-body")))


class FileTest(unittest.TestCase):
    def test_scores_and_comment(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = os.path.join(tmp, "results", "resilience", "demo")
            os.makedirs(work)
            for name, record in (("abort-storm", raw("abort-storm", liveness_ok=20)),
                                 ("fd-exhaustion", raw("fd-exhaustion", server_cpu_cores=1.2))):
                with open(os.path.join(work, f"{name}.result.json"), "w") as f:
                    json.dump(record, f)
            out = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/resilience_results.py"),
                                  work, "demo", "demo", "abort-storm", "fd-exhaustion"],
                                 capture_output=True, text=True, check=True).stdout
            scored = json.loads(out)
            self.assertEqual((scored["passed"], scored["total"]), (1.5, 2))
            with open(os.path.join(tmp, "results", "resilience", "demo.json"), "w") as f:
                f.write(out)
            comment = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/resilience_comment.py"), "demo"],
                                     cwd=tmp, capture_output=True, text=True, check=True).stdout
            self.assertIn("| `fd-exhaustion` | descriptors | ⚠️ degraded |", comment)
            self.assertIn("90% (not judged)", comment)
            self.assertNotIn("(not judged)", comment.split("`fd-exhaustion`")[0])


if __name__ == "__main__":
    unittest.main()
