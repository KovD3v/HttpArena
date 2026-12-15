"""The json profile: its corpus (scripts/json_bodies.py), the contract it
shares with validation and the load-time check (apply_patch, transform,
expected, fill, split), the patches it draws, the check itself
(scripts/json_checker.py), and how the gcannon adapter
(scripts/lib/tools/gcannon.sh) runs and reads it."""

import importlib.util
import itertools
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "scripts/lib/tools/gcannon.sh"
CHECKER = ROOT / "scripts/json_checker.py"

_spec = importlib.util.spec_from_file_location("json_bodies", ROOT / "scripts/json_bodies.py")
bodies = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bodies)


def adapter(script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(ADAPTER)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


class RngTests(unittest.TestCase):
    def test_the_same_numbers_everywhere(self):
        # pinned: a change here changes every corpus made from it
        r = bodies.Rng(42)
        self.assertEqual([r.randint(0, 10**6) for _ in range(5)], [777587, 167678, 292134, 360910, 39877])
        self.assertEqual(r.random(), 0.8682280765465323)

    def test_same_seed_same_stream(self):
        a, b = bodies.Rng(7), bodies.Rng(7)
        self.assertEqual([a.getrandbits(100) for _ in range(20)], [b.getrandbits(100) for _ in range(20)])


class CorpusTests(unittest.TestCase):
    def test_the_first_requests_are_the_corpus_measured(self):
        # the whole corpus is checked against CORPUS_FINGERPRINT when it is
        # written; its first 64 requests here, which take a second
        self.assertEqual(bodies.fingerprint(bodies.request(i) for i in range(64)),
                         "e1ef47b82066d993e0e73bde6edf0a2efa14ea660fd5833823a1936a100e15ef")

    def test_a_request(self):
        for i in (0, 1, 22, 23, 100):
            t = bodies.request(i)
            head, _, body = t.partition(b"\r\n\r\n")
            self.assertTrue(head.startswith(b"POST /json?k={RAND:100000000:999999999} HTTP/1.1\r\n"))
            # the placeholders are filled with numbers as wide as the ones they
            # stood for in the document, so Content-Length is the filled body's
            k, doc, ops, filled = bodies.split(bodies.fill(t, bodies.Rng(i)))
            self.assertIn(b"Content-Length: %d" % len(filled), head)
            self.assertTrue(filled.startswith(b'{"doc":'))
            kib = bodies.SIZES[i % len(bodies.SIZES)]
            self.assertEqual(len(bodies.encode(doc, ascii=i % 3 == 0)), kib * 1024)
            self.assertTrue(4 + kib // 2 <= len(ops) <= 8 + kib // 2)
            self.assertTrue(100000000 <= k <= 999999999)
            self.assertLessEqual(bodies.depth(doc), bodies.MAX_DEPTH)
            self.assertLessEqual(bodies.depth(bodies.apply_patch(doc, ops)), bodies.MAX_DEPTH)
            self.assertIsInstance(doc, (dict, list))

    def test_no_two_fills_are_the_same_bytes(self):
        t = bodies.request(5)
        self.assertNotEqual(bodies.fill(t, bodies.Rng(1)), bodies.fill(t, bodies.Rng(2)))

    def test_a_corpus_is_checked_byte_for_byte_and_alone(self):
        # corpus_ok hashes the files themselves, and wants nothing else there
        # that gcannon's --raw-dir would send; a stand-in fingerprint over two
        # requests keeps this fast
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d)
            first = [bodies.request(0), bodies.request(1)]
            old = (bodies.CORPUS_SIZE, bodies.CORPUS_FINGERPRINT)
            try:
                bodies.CORPUS_SIZE, bodies.CORPUS_FINGERPRINT = 2, bodies.fingerprint(first)
                self.assertFalse(bodies.corpus_ok(out))
                (out / "stray.txt").write_text("sent too")
                self.assertEqual(bodies.write_corpus(out), bodies.CORPUS_FINGERPRINT)
                self.assertEqual(sorted(p.name for p in out.iterdir()), ["0000.raw", "0001.raw"])
                self.assertTrue(bodies.corpus_ok(out))
                (out / ".hidden").write_text("gcannon skips it")
                (out / "sub").mkdir()
                self.assertTrue(bodies.corpus_ok(out))
                (out / "extra.raw").write_bytes(first[0])
                self.assertFalse(bodies.corpus_ok(out))
                (out / "extra.raw").unlink()
                (out / "0001.raw").write_bytes(first[1].replace(b"Host", b"host"))
                self.assertFalse(bodies.corpus_ok(out))
            finally:
                bodies.CORPUS_SIZE, bodies.CORPUS_FINGERPRINT = old


class PatchTests(unittest.TestCase):
    def test_add_remove_replace(self):
        doc = {"o": {"a": 1}, "l": [10, 20, 30]}
        bodies.apply_patch(doc, [
            {"op": "add", "path": "/o/b", "value": [1]},        # a new member
            {"op": "add", "path": "/o/a", "value": 2},          # add over a member replaces it
            {"op": "add", "path": "/l/0", "value": 5},          # put in, the rest move up
            {"op": "add", "path": "/l/4", "value": 40},         # at the end, by index
            {"op": "add", "path": "/l/-", "value": 50},         # at the end, by "-"
            {"op": "remove", "path": "/l/1"},                   # the rest move down
            {"op": "replace", "path": "/l/1", "value": {"x": None}},
            {"op": "remove", "path": "/o/b"}])
        self.assertEqual(doc, {"o": {"a": 2}, "l": [5, {"x": None}, 30, 40, 50]})

    def test_each_operation_reads_what_the_last_left(self):
        doc = {"l": [0, 1, 2, 3]}
        bodies.apply_patch(doc, [{"op": "remove", "path": "/l/0"}, {"op": "remove", "path": "/l/0"},
                                 {"op": "add", "path": "/m", "value": {}}, {"op": "add", "path": "/m/n", "value": []},
                                 {"op": "add", "path": "/m/n/-", "value": 1}])
        self.assertEqual(doc, {"l": [2, 3], "m": {"n": [1]}})

    def test_pointers(self):
        doc = {"a/b": 0, "m~n": 0, "~1": 0, "": {"": 0}, "-": [], "0": {"1": 0}}
        bodies.apply_patch(doc, [{"op": "replace", "path": "/a~1b", "value": 1},
                                 {"op": "replace", "path": "/m~0n", "value": 2},
                                 {"op": "replace", "path": "/~01", "value": 3},     # "~1", not "/"
                                 {"op": "replace", "path": "//", "value": 4},
                                 {"op": "add", "path": "/-/-", "value": 5},         # a key, then the end
                                 {"op": "replace", "path": "/0/1", "value": 6}])
        self.assertEqual(doc, {"a/b": 1, "m~n": 2, "~1": 3, "": {"": 4}, "-": [5], "0": {"1": 6}})
        self.assertEqual(bodies.pointer(["a/b", "~1", "", 3]), "/a~1b/~01//3")

    def test_what_does_not_apply(self):
        for op in ({"op": "remove", "path": "/missing"}, {"op": "replace", "path": "/missing", "value": 1},
                   {"op": "add", "path": "/l/3", "value": 1}, {"op": "remove", "path": "/l/2"},
                   {"op": "remove", "path": "/l/01"}, {"op": "add", "path": "/l/-1", "value": 1},
                   {"op": "add", "path": "", "value": 1}, {"op": "add", "path": "/n/x", "value": 1},
                   {"op": "move", "from": "/n", "path": "/m"}, {"op": "add", "path": "/m"}, ["add", "/m", 1]):
            with self.assertRaises(ValueError, msg=op):
                bodies.apply_patch({"l": [1, 2], "n": 5}, [op])

    def test_values_are_copied(self):
        value = {"in": [1, 2]}
        doc = bodies.apply_patch({}, [{"op": "add", "path": "/a", "value": value},
                                      {"op": "add", "path": "/a/in/-", "value": 3}])
        self.assertEqual((doc, value), ({"a": {"in": [1, 2, 3]}}, {"in": [1, 2]}))

    def test_expected_patches_then_reorders(self):
        doc = {"l": [1, 2, 3]}
        self.assertEqual(bodies.expected(doc, [{"op": "add", "path": "/l/0", "value": 0}], 1), {"l": [0, 3, 2, 1]})
        self.assertEqual(doc, {"l": [1, 2, 3]})

    def test_drawn_patches(self):
        r = bodies.Rng(11)
        seen = set()
        for n in range(60):
            doc = bodies.document(r, size=r.randint(2_000, 24_000))
            before = json.dumps(doc)
            ops = bodies.patch(r, doc, 20)
            self.assertEqual(json.dumps(doc), before)             # the document is left as it was
            self.assertEqual(len(ops), 20)
            out = json.loads(before)
            for op in ops:                                        # every operation applies, in order
                self.assertIn(op["op"], ("add", "remove", "replace"))
                self.assertNotEqual(op["path"], "")
                parent = out
                for t in op["path"][1:].split("/")[:-1]:
                    parent = bodies._child(parent, t.replace("~1", "/").replace("~0", "~"))
                last = op["path"].rsplit("/", 1)[1]
                into = "key" if isinstance(parent, dict) else "-" if last == "-" else "index"
                seen.add((op["op"], into))
                bodies.apply_patch(out, [op])
            self.assertLessEqual(bodies.depth(out), bodies.MAX_DEPTH)
        for want in (("add", "key"), ("add", "index"), ("add", "-"), ("remove", "key"), ("remove", "index"),
                     ("replace", "key"), ("replace", "index")):
            self.assertIn(want, seen)

    def test_the_same_patches_everywhere(self):
        self.assertEqual(bodies.patch(bodies.Rng(3), {"a": [1, 2, 3], "b": {}}, 6),
                         bodies.patch(bodies.Rng(3), {"a": [1, 2, 3], "b": {}}, 6))


class TransformTests(unittest.TestCase):
    def test_reversed_then_rotated(self):
        abcd = ["a", "b", "c", "d"]
        self.assertEqual(bodies.transform(abcd, 0), ["d", "c", "b", "a"])
        self.assertEqual(bodies.transform(abcd, 1), ["a", "d", "c", "b"])
        self.assertEqual(bodies.transform(abcd, 2), ["b", "a", "d", "c"])
        self.assertEqual(bodies.transform(abcd, 5), bodies.transform(abcd, 1))
        self.assertEqual(bodies.transform([], 3), [])
        self.assertEqual(bodies.transform([9], 3), [9])

    def test_every_depth_objects_kept(self):
        doc = {"version": 4, "tags": ["a", "b", "c", "d"],
               "orders": [{"uid": 482913077, "lines": [1, 2, 3]}, {"uid": 731004512, "lines": []}]}
        self.assertEqual(bodies.transform(doc, 2),
                         {"version": 4, "tags": ["b", "a", "d", "c"],
                          "orders": [{"uid": 731004512, "lines": []}, {"uid": 482913077, "lines": [2, 1, 3]}]})

    def test_types_count(self):
        self.assertIsNone(bodies.differs([1, 2.5, "x", None, True], [1, 2.5, "x", None, True]))
        self.assertIsNotNone(bodies.differs([1.0], [1]))
        self.assertIsNotNone(bodies.differs([True], [1]))
        self.assertIsNotNone(bodies.differs({}, []))


_CONNECTIONS = itertools.count()


class _Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    honest = True
    deep = False
    lengths = None                    # Content-Length of every request, by connection

    def setup(self):
        super().setup()
        self.connection_no = next(_CONNECTIONS)

    def log_message(self, *args):
        pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        k = int(parse_qs(urlparse(self.path).query)["k"][0])
        sent = json.loads(raw)
        if self.lengths is not None:
            self.lengths.setdefault(self.connection_no, []).append(len(raw))
        # a dishonest server leaves the patch out, as a document that can't be
        # changed would; a deep one answers once too deep for Python to read
        out = json.dumps(bodies.expected(sent["doc"], sent["patch"] if self.honest else [], k)).encode()
        if self.deep:
            type(self).deep = False
            out = b"[" * 20000 + b"]" * 20000
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class CheckerTests(unittest.TestCase):
    def run_checker(self, honest, **more):
        handler = type("H", (_Server,), {"honest": honest, **more})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as d:
            for i in range(4):
                pathlib.Path(d, f"{i:04d}.raw").write_bytes(bodies.request(i))
            r = subprocess.run([sys.executable, str(CHECKER), "--corpus", d, "--port", str(server.server_address[1]),
                                "--delay", "0.2", "--", sys.executable, "-c", "import time; print('gcannon'); time.sleep(1.5)"],
                               capture_output=True, text=True, check=False)
        server.shutdown()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("gcannon", r.stdout)
        line = [l for l in r.stdout.splitlines() if l.startswith("JSONCHECK ")][-1]
        return json.loads(line[len("JSONCHECK "):])

    def test_right_answers(self):
        v = self.run_checker(honest=True)
        self.assertGreater(v["checked"], 5)
        self.assertEqual((v["wrong"], v["errors"]), (0, 0))

    def test_wrong_answers_are_caught(self):
        v = self.run_checker(honest=False)
        self.assertGreater(v["wrong"], 5)
        self.assertIn("with k=", v["first_wrong"])

    def test_an_answer_nested_too_deep_is_wrong_and_the_checks_go_on(self):
        # 20,000 deep: a RecursionError in Python's parser where its limit is
        # lower (it is one wrong answer), a wrong document where it isn't
        v = self.run_checker(honest=True, deep=True)
        self.assertEqual((v["wrong"], v["errors"]), (1, 0))
        self.assertGreater(v["checked"], 25)

    def test_one_template_a_connection_as_gcannon_sends(self):
        lengths = {}
        v = self.run_checker(honest=True, lengths=lengths)
        self.assertGreater(v["checked"], 25)
        for sent in lengths.values():          # placeholders keep a template's length
            self.assertLessEqual(len(sent), 25)
            self.assertEqual(len(set(sent)), 1)
        self.assertGreater(max(len(s) for s in lengths.values()), 1)


class AdapterTests(unittest.TestCase):
    def test_args(self):
        r = adapter('PORT=8080 THREADS=64 REQUESTS_DIR=/req gcannon_build_args json 4096 1 15s 25')
        self.assertEqual(r.returncode, 0, r.stderr)
        line = " ".join(r.stdout.split("\n"))
        for want in ("--raw-dir /req/json", "-c 4096", "-r 25", "-d 15s"):
            self.assertIn(want, line)
        self.assertNotIn("--raw ", line)
        self.assertNotIn("--seed", line)          # gcannon_run adds one for every round

    def test_a_seed_for_every_round(self):
        r = adapter('json_round_seed; json_round_seed')
        self.assertEqual(r.returncode, 0, r.stderr)
        seeds = r.stdout.split()
        self.assertEqual(len(seeds), 2)
        self.assertTrue(all(s.isdigit() for s in seeds))
        self.assertNotEqual(seeds[0], seeds[1])
        r = adapter('json_round_seed; json_round_seed', JSON_SEED="77")
        self.assertEqual(r.stdout.split(), ["77", "77"])

    def verdict(self, **v):
        out = "gcannon output\n2xx=1000\nJSONCHECK " + json.dumps({"checked": 0, "wrong": 0, "errors": 0, **v})
        return adapter('_gcannon_json_check "$OUT"', OUT=out)

    def test_a_run_with_every_answer_right_counts(self):
        r = self.verdict(checked=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("300 answers checked", r.stderr)

    def test_one_wrong_answer_and_the_run_does_not_count(self):
        r = self.verdict(checked=300, wrong=1, first_wrong="request 0042.raw with k=7: $[0] differs")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("1 of 300", r.stderr)

    def test_too_few_answers_and_the_run_does_not_count(self):
        r = self.verdict(checked=3)
        self.assertNotEqual(r.returncode, 0)

    def test_no_verdict_and_the_run_does_not_count(self):
        r = adapter('_gcannon_json_check "$OUT"', OUT="Usage: gcannon <url> -c <conns>")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
