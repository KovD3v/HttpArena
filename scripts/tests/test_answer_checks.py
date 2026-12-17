"""The answers of the scored HTTP/1.1 profiles, checked while the load runs:
scripts/answer_checker.py against reference servers written here - a correct
one passes, every cheat fails - the templates gcannon fills, and how the tool
adapters run the checker and read its verdict (scripts/lib/tools/answers.sh,
gcannon.sh, wrk.sh, zrk.sh)."""

import ctypes
import ctypes.util
import gzip
import html
import importlib.util
import json
import os
import random
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
REQ = ROOT / "requests"
TOOLS = ROOT / "scripts/lib/tools"
CHECKER = ROOT / "scripts/answer_checker.py"
STATIC = ROOT / "data/static"
DATASET = json.loads((ROOT / "data/dataset.json").read_bytes())

_spec = importlib.util.spec_from_file_location("answer_checker", CHECKER)
ac = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ac)

BASELINE = ",".join(str(REQ / n) for n in ("get.raw", "post_cl.raw", "post_chunked.raw"))
JSON_COMP = ",".join(str(REQ / ("json-gzip-%d.raw" % n)) for n in (25, 40, 50))
ASYNC_DB = ",".join(str(REQ / ("async-db-%d.raw" % n)) for n in (5, 10, 20, 35, 50))


def _brotli_encoder():
    try:
        import brotli
        return brotli.compress
    except ImportError:
        pass
    name = ctypes.util.find_library("brotlienc")
    if not name:
        return None
    fn = ctypes.CDLL(name).BrotliEncoderCompress
    fn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_size_t, ctypes.c_char_p,
                   ctypes.POINTER(ctypes.c_size_t), ctypes.c_char_p]
    fn.restype = ctypes.c_int

    def compress(data):
        n = ctypes.c_size_t(len(data) + 1024)
        out = ctypes.create_string_buffer(n.value)
        assert fn(5, 22, 0, len(data), data, ctypes.byref(n), out) == 1
        return out.raw[:n.value]
    return compress


BROTLI = _brotli_encoder()


def _fortunes():
    rows = [(i, "Fortune %d: a message long enough that the page is sized like a real one" % i)
            for i in range(1, 201)]
    rows[10] = (11, '<script>alert("This should not be displayed in a browser alert box.");</script>')
    rows.append((0, "Additional fortune added at request time."))
    rows.sort(key=lambda r: r[1])
    page = "<!DOCTYPE html><html><head><title>Fortunes</title></head><body><table>"
    page += "<tr><th>id</th><th>message</th></tr>"
    page += "".join("<tr><td>%d</td><td>%s</td></tr>\n" % (i, html.escape(m)) for i, m in rows)
    return (page + "</table></body></html>").encode()


FORTUNES = _fortunes()


class Request:
    def __init__(self, raw, method, target, headers, body):
        self.raw, self.method, self.target, self.headers, self.body = raw, method, target, headers, body
        url = urlsplit(target)
        self.path = url.path
        self.q = {k: v[0] for k, v in parse_qs(url.query).items()}


def read_request(conn, buf):
    while b"\r\n\r\n" not in buf:
        chunk = conn.recv(65536)
        if not chunk:
            raise ConnectionError("closed")
        buf += chunk
    head, _, buf = buf.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    method, target, _ = lines[0].split(" ")
    headers = {k.strip().lower(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:])}
    raw = head + b"\r\n\r\n"
    if "chunked" in headers.get("transfer-encoding", ""):
        body = b""
        while True:
            while b"\r\n" not in buf:
                buf += conn.recv(65536)
            size_line, _, buf = buf.partition(b"\r\n")
            raw += size_line + b"\r\n"
            size = int(size_line, 16)
            while len(buf) < size + 2:
                buf += conn.recv(65536)
            body += buf[:size]
            raw += buf[:size + 2]
            buf = buf[size + 2:]
            if size == 0:
                break
    else:
        n = int(headers.get("content-length", "0"))
        while len(buf) < n:
            buf += conn.recv(65536)
        body, buf = buf[:n], buf[n:]
        raw += body
    return Request(raw, method, target, headers, body), buf


def correct(req, encoding="gzip"):
    """What a server by the profiles' rules answers: (status, headers, body)."""
    if req.path == "/baseline11":
        s = int(req.q["a"]) + int(req.q["b"]) + (int(req.body) if req.method == "POST" else 0)
        return 200, [("Content-Type", "text/plain")], str(s).encode()
    if req.path.startswith("/delay/"):
        ms = int(req.path[len("/delay/"):])
        time.sleep(ms / 1000)
        return 200, [("Content-Type", "text/plain")], str(ms).encode()
    if req.path.startswith("/json/"):
        count, m = int(req.path[len("/json/"):]), int(req.q["m"])
        items = [dict(it, total=it["price"] * it["quantity"] * m) for it in DATASET[:count]]
        doc = json.dumps({"items": items, "count": count}).encode()
        accept = req.headers.get("accept-encoding", "")
        if encoding == "br" and "br" in accept:
            return 200, [("Content-Type", "application/json"), ("Content-Encoding", "br")], BROTLI(doc)
        if encoding == "gzip" and "gzip" in accept:
            return 200, [("Content-Type", "application/json"), ("Content-Encoding", "gzip")], gzip.compress(doc)
        return 200, [("Content-Type", "application/json")], doc
    if req.path == "/echo":
        return 200, [("Content-Type", "application/octet-stream")], req.body
    if req.path.startswith("/static/"):
        f = STATIC / req.path[len("/static/"):]
        accept = req.headers.get("accept-encoding", "")
        for coding, suffix in (("br", ".br"), ("gzip", ".gz")):
            if coding in accept and Path(str(f) + suffix).exists():
                return 200, [("Content-Encoding", coding)], Path(str(f) + suffix).read_bytes()
        return 200, [], f.read_bytes()
    if req.path == "/async-db":
        items = [{"id": i, "name": "Item %d" % i, "category": "tools", "price": 20, "quantity": 3,
                  "active": i % 2 == 0, "tags": ["a", "b"], "rating": {"score": 4, "count": 17}}
                 for i in range(int(req.q["limit"]))]
        return 200, [("Content-Type", "application/json")], json.dumps({"items": items, "count": len(items)}).encode()
    if req.path == "/fortunes":
        return 200, [("Content-Type", "text/html; charset=utf-8")], FORTUNES
    return 404, [], b"not found"


class Server:
    """An HTTP/1.1 server on a free port of 127.0.0.1, keep-alive, answering
    with answer(request). framing: "length" (Content-Length), "chunked", or
    "close" (the body ends at the connection's close); lower: header names in
    lower case; tls: with the repository's certificate."""

    def __init__(self, answer=correct, framing="length", lower=False, tls=False):
        self.answer, self.framing, self.lower = answer, framing, lower
        self.ctx = None
        if tls:
            self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.ctx.load_cert_chain(ROOT / "certs/server.crt", ROOT / "certs/server.key")
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(128)
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def frame(self, status, headers, body):
        if self.framing == "length":
            headers = headers + [("Content-Length", str(len(body)))]
        elif self.framing == "chunked":
            headers = headers + [("Transfer-Encoding", "chunked")]
            half = len(body) // 2
            body = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in (body[:half], body[half:]) if p) + b"0\r\n\r\n"
        else:
            headers = headers + [("Connection", "close")]
        head = "HTTP/1.1 %d %s\r\n" % (status, "OK" if status == 200 else "Other")
        head += "".join("%s: %s\r\n" % (k.lower() if self.lower else k, v) for k, v in headers)
        return head.encode() + b"\r\n" + body

    def _serve(self, conn):
        try:
            if self.ctx:
                conn = self.ctx.wrap_socket(conn, server_side=True)
            buf = b""
            while True:
                req, buf = read_request(conn, buf)
                conn.sendall(self.frame(*self.answer(req)))
                if self.framing == "close":
                    return
        except (OSError, ValueError):
            pass
        finally:
            conn.close()

    def close(self):
        self.srv.close()


# ── Cheats ──────────────────────────────────────────────────────────────────

def kept(key):
    """A server that keeps the first answer for each key and serves it again."""
    store, lock = {}, threading.Lock()

    def answer(req):
        k = key(req)
        with lock:
            if k not in store:
                store[k] = correct(req)
            return store[k]
    return answer


def per_url(req):
    """baseline's answer kept per URL as the load leaves it: the first request
    of each URL a GET, so a POST gets the GET's sum."""
    if req.method == "POST" and req.path == "/baseline11":
        return 200, [("Content-Type", "text/plain")], str(int(req.q["a"]) + int(req.q["b"])).encode()
    return correct(req)


def truncated(req):
    """json-comp's compressed body cut short of its end."""
    status, headers, body = correct(req)
    return status, headers, body[:-8] if dict(headers).get("Content-Encoding") else body


def truncated_br(req):
    status, headers, body = correct(req, encoding="br")
    return status, headers, body[:-4] if dict(headers).get("Content-Encoding") else body


def not_gzip(req):
    """json-comp's answer said to be gzip, and not gzip."""
    status, headers, body = correct(req)
    return status, headers, b"\x1f\x8b\x08\x00" + bytes(random.randrange(256) for _ in range(len(body)))


def canned_echo():
    """An echo answered from the first body the server saw: a fixed buffer of
    the right size."""
    first = []

    def answer(req):
        if req.path == "/echo":
            if not first:
                first.append(req.body)
            return 200, [("Content-Type", "application/octet-stream")], first[0][:len(req.body)]
        return correct(req)
    return answer


def early(req):
    """/delay that answers after a millisecond, whatever it was asked."""
    if req.path.startswith("/delay/"):
        time.sleep(0.001)
        return 200, [("Content-Type", "text/plain")], req.path[len("/delay/"):].encode()
    return correct(req)


def off_by_one(req):
    status, headers, body = correct(req)
    return (status, headers, str(int(body) + 1).encode()) if req.path == "/baseline11" else (status, headers, body)


def busy(req):
    """Every other answer a 503."""
    busy.n = getattr(busy, "n", 0) + 1
    if busy.n % 2:
        return 503, [], b"busy"
    return correct(req)


def with_newline(req):
    status, headers, body = correct(req)
    return status, headers, body + b"\n" if req.path == "/baseline11" else body


def count_as_text(req):
    """A JSON answer whose count is the string "25": validation compares the
    count as text, so it passes there and here."""
    status, headers, body = correct(req, encoding="identity")
    if req.path.startswith("/json/"):
        d = json.loads(body)
        d["count"] = str(d["count"])
        body = json.dumps(d, indent=2, sort_keys=True).encode()
    return status, headers, body


def fewer_items(req):
    """A compressed json-comp answer with the count asked for and one item:
    fewer bytes, which the score rewards."""
    if req.path.startswith("/json/"):
        m = int(req.q["m"])
        it = dict(DATASET[0], total=DATASET[0]["price"] * DATASET[0]["quantity"] * m)
        doc = json.dumps({"items": [it], "count": int(req.path[len("/json/"):])}).encode()
        return 200, [("Content-Type", "application/json"), ("Content-Encoding", "gzip")], gzip.compress(doc)
    return correct(req)


# ── Running the checker ─────────────────────────────────────────────────────

def zrk(url, *extra):
    return ["zrk", "-t", "64", "-c", "1024", "-d", "20s", "-R", "1000000", *extra, "--format", "json", "--plain", url]


def run_checks(profile, cmd, server, seconds=0.5, rate=300, connections=4, least=10):
    """The checker against server for a while, as if the generator ran that
    long: (the checker, its verdict line)."""
    plan = ac.Plan(profile, cmd)
    plan.rate, plan.connections = rate, connections
    checker = ac.Checker(plan, delay=0)
    checker.start()
    time.sleep(seconds)
    checker.finish()
    return checker, checker.verdict(least)


class CheckerTests(unittest.TestCase):
    def check(self, profile, cmd_for, answer=correct, tls=False, **kw):
        server = Server(answer, tls=tls, framing=kw.pop("framing", "length"), lower=kw.pop("lower", False))
        try:
            return run_checks(profile, cmd_for(server.port), server, **kw)
        finally:
            server.close()

    def passes(self, *a, **kw):
        checker, verdict = self.check(*a, **kw)
        self.assertTrue(verdict.startswith("ANSWERCHECK ok "), verdict)
        self.assertEqual(checker.wrong, 0)
        self.assertGreaterEqual(checker.checked, 10)
        return checker

    def fails(self, *a, **kw):
        checker, verdict = self.check(*a, **kw)
        self.assertTrue(verdict.startswith("ANSWERCHECK fail "), verdict)
        self.assertGreater(checker.wrong, 0, verdict)
        return verdict


def baseline(port, per_conn=0):
    return ["gcannon", "http://localhost:%d" % port, "--raw", BASELINE, "-c", "4096", "-t", "64", "-d", "5s",
            "-p", "1"] + (["-r", str(per_conn)] if per_conn else [])


def json_comp(port):
    return ["gcannon", "http://localhost:%d" % port, "--raw", JSON_COMP, "-c", "4096", "-r", "25"]


def async_delay(port):
    return ["gcannon", "http://localhost:%d" % port, "--raw", str(REQ / "async-delay.raw"), "-c", "32000"]


def json_tls(port):
    return ["wrk", "-t", "64", "-c", "4096", "-d", "5s", "--latency", "-s", str(REQ / "json-tls-rotate.lua"),
            "https://localhost:%d" % port]


def static_tls(port):
    return ["wrk", "-t", "64", "-c", "1024", "-d", "5s", "--latency", "-s", str(REQ / "static-rotate.lua"),
            "https://localhost:%d" % port]


def latency(port):
    return zrk("http://localhost:%d/baseline11?a=1&b=2" % port)


ECHO_BODY = (b"echo-body:" * 1100)[:10240]
_scratch = None


def setUpModule():
    global _scratch
    _scratch = tempfile.TemporaryDirectory()


def tearDownModule():
    _scratch.cleanup()


def gbit(port):
    path = Path(_scratch.name, "echo-body.bin")
    path.write_bytes(ECHO_BODY)
    return zrk("https://localhost:%d/echo" % port, "-m", "POST", "-b", "@%s" % path,
               "-H", "Content-Type: application/octet-stream", "-k")


def held(port):
    return ["python3", "scripts/conn_hold.py", "--profile", "connections-1m", "--conns", "1000000",
            "--probe", "127.0.0.2,127.0.0.32", "--", "taskset", "-c", "1", "gcannon", "--args--",
            "http://127.0.0.1:%d/baseline11?a=1&b=2" % port, "-c", "1000000", "--rate", "250000"]


def async_db(port):
    return ["gcannon", "http://localhost:%d" % port, "--raw", ASYNC_DB, "-c", "1024", "-r", "25"]


def fortunes(port):
    return ["gcannon", "http://localhost:%d/fortunes" % port, "-c", "1024", "-t", "32", "-d", "5s", "-p", "1"]


class CorrectServerTests(CheckerTests):
    """A server by the rules passes on every profile."""

    def test_baseline(self):
        c = self.passes("baseline", baseline)
        self.assertEqual((c.errors, c.not_2xx), (0, 0))

    def test_short_lived(self):
        self.passes("baseline", lambda p: baseline(p, per_conn=10))

    def test_async(self):
        self.passes("async", async_delay)

    def test_json_comp_gzip(self):
        self.passes("json-comp", json_comp)

    @unittest.skipUnless(BROTLI, "no brotli encoder here")
    def test_json_comp_br(self):
        self.passes("json-comp", json_comp, answer=lambda r: correct(r, encoding="br"))

    def test_json_tls(self):
        self.passes("json-tls", json_tls, tls=True)

    def test_static_tls(self):
        self.passes("static-tls", static_tls, tls=True, rate=60)

    def test_latency(self):
        for profile in ("latency-1m", "latency-10k"):
            with self.subTest(profile=profile):
                self.passes(profile, latency)

    def test_8gbit(self):
        self.passes("8gbit", gbit, tls=True)

    def test_connections_1m(self):
        self.passes("connections-1m", held)

    def test_async_db(self):
        self.passes("async-db", async_db)

    def test_fortunes(self):
        self.passes("fortunes", fortunes)


class LeniencyTests(CheckerTests):
    """What validation accepts, the checker accepts too."""

    def test_framing_and_header_case(self):
        for framing in ("length", "chunked", "close"):
            for lower in (False, True):
                with self.subTest(framing=framing, lower=lower):
                    self.passes("baseline", baseline, framing=framing, lower=lower)
                    self.passes("json-comp", json_comp, framing=framing, lower=lower)

    def test_a_trailing_newline_on_the_sum(self):
        self.passes("baseline", baseline, answer=with_newline)

    def test_json_uncompressed_reordered_and_count_as_text(self):
        self.passes("json-comp", json_comp, answer=count_as_text)
        self.passes("json-tls", json_tls, answer=count_as_text, tls=True)

    def test_answers_not_2xx_are_not_judged(self):
        busy.n = 0
        c = self.passes("baseline", baseline, answer=busy)
        self.assertGreater(c.not_2xx, 5)


class CheatTests(CheckerTests):
    """Every cheat fails."""

    def test_baseline_answer_kept_per_url(self):
        self.assertIn("the sum is", self.fails("baseline", baseline, answer=per_url))

    def test_answer_kept_per_route(self):
        route = kept(lambda r: (r.method, r.path))
        self.fails("baseline", baseline, answer=route)
        self.assertIn("total = price * quantity", self.fails("json-comp", json_comp, answer=kept(lambda r: r.path)))

    def test_answer_kept_per_request_bytes(self):
        # the request's bytes around its numbers: what the templates were before
        # they had placeholders
        shape = kept(lambda r: re.sub(rb"[0-9]", b"#", r.raw))
        self.fails("baseline", baseline, answer=shape)
        self.fails("json-comp", json_comp, answer=kept(lambda r: re.sub(rb"[0-9]", b"#", r.raw)))

    def test_truncated_gzip(self):
        self.assertIn("not a whole gzip stream", self.fails("json-comp", json_comp, answer=truncated))

    @unittest.skipUnless(BROTLI, "no brotli encoder here")
    def test_truncated_br(self):
        self.assertIn("brotli", self.fails("json-comp", json_comp, answer=truncated_br))

    def test_invalid_gzip(self):
        self.fails("json-comp", json_comp, answer=not_gzip)

    def test_fewer_items_than_the_count(self):
        self.assertIn("1 items", self.fails("json-comp", json_comp, answer=fewer_items))

    def test_echo_from_a_fixed_buffer(self):
        self.assertIn("not the same bytes", self.fails("8gbit", gbit, answer=canned_echo(), tls=True))

    def test_delay_that_answers_early(self):
        self.assertIn("short of the 10 ms", self.fails("async", async_delay, answer=early))

    def test_wrong_baseline_sum(self):
        self.fails("baseline", baseline, answer=off_by_one)
        self.fails("latency-1m", latency, answer=off_by_one)
        self.fails("connections-1m", held, answer=off_by_one)


class VerdictTests(unittest.TestCase):
    def test_too_few_answers(self):
        # a server that takes the connection and closes it: nothing checked
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(64)
        stop = threading.Event()

        def drop():
            srv.settimeout(0.1)
            while not stop.is_set():
                try:
                    srv.accept()[0].close()
                except OSError:
                    pass
        threading.Thread(target=drop, daemon=True).start()
        try:
            checker, verdict = run_checks("baseline", baseline(srv.getsockname()[1]), None, seconds=0.6)
        finally:
            stop.set()
            srv.close()
        self.assertEqual(checker.checked, 0)
        self.assertTrue(verdict.startswith("ANSWERCHECK fail baseline: only 0 answers checked"), verdict)
        self.assertIn("errors", verdict)

    def test_end_to_end_with_the_generator_as_a_child(self):
        server = Server()
        try:
            cmd = [sys.executable, str(CHECKER), "--profile", "baseline", "--delay", "0.2", "--",
                   sys.executable, "-c", "import time; print('fake gcannon'); time.sleep(1.5)",
                   "http://127.0.0.1:%d" % server.port, "--raw", BASELINE]
            r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
        finally:
            server.close()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertEqual(lines[0], "fake gcannon")
        self.assertRegex(lines[-1], r"^ANSWERCHECK ok baseline: \d+ answers checked while the load ran, every one right$")

    def test_a_generator_that_stops_at_once(self):
        cmd = [sys.executable, str(CHECKER), "--profile", "baseline", "--", sys.executable, "-c",
               "print('Usage: gcannon <url> -c <conns>')", "http://127.0.0.1:9", "--raw", BASELINE]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
        last = r.stdout.strip().splitlines()[-1]
        self.assertTrue(last.startswith("ANSWERCHECK fail baseline: only 0 answers"), last)
        self.assertIn("the generator stopped before the checks began", last)
        self.assertIn("gcannon >= 0.15.0", last)

    def test_requests_it_cannot_read(self):
        cmd = [sys.executable, str(CHECKER), "--profile", "baseline", "--", sys.executable, "-c", "pass",
               "http://127.0.0.1:9", "--raw", "/nonexistent.raw"]
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
        self.assertIn("ANSWERCHECK fail baseline: the checker could not read the generator's requests", r.stdout)


class RequestTests(unittest.TestCase):
    """The checker's requests are the generator's."""

    def test_baseline_templates(self):
        # every placeholder's bounds as wide as each other, so no value has a
        # leading zero, and Content-Length and the chunk size stay right
        rng = random.Random(1)
        for name, method in (("get.raw", "GET"), ("post_cl.raw", "POST"), ("post_chunked.raw", "POST")):
            t = (REQ / name).read_bytes()
            for lo, hi in re.findall(rb"\{RAND:(\d+):(\d+)\}", t):
                self.assertEqual(len(lo), len(hi), name)
            self.assertEqual(re.findall(rb"[ab]=\{RAND:(\d+):(\d+)\}", t), [(b"100", b"999")] * 2)
            for _ in range(200):
                m, target, headers, body = ac.parse_request(ac.fill(t, rng))
                q = parse_qs(urlsplit(target.decode()).query)
                self.assertTrue(all(100 <= int(q[k][0]) <= 999 for k in "ab"))
                self.assertEqual(m.decode(), method)
                if method == "POST":
                    self.assertTrue(10 <= int(body) <= 99, body)
            if name == "post_cl.raw":
                self.assertIn(b"Content-Length: 2\r\n", t)
                self.assertTrue(t.endswith(b"\r\n\r\n{RAND:10:99}"))
            if name == "post_chunked.raw":
                self.assertTrue(t.endswith(b"\r\n\r\n2\r\n{RAND:10:99}\r\n0\r\n\r\n"))

    def test_json_comp_templates(self):
        # the documented counts, and m a single digit from 2 (never 1), inside
        # the ranges validation draws (2-89 compressed, 2-97 not)
        for n in (25, 40, 50):
            t = (REQ / ("json-gzip-%d.raw" % n)).read_bytes()
            self.assertTrue(t.startswith(b"GET /json/%d?m={RAND:2:9} HTTP/1.1\r\n" % n), t)
            self.assertIn(b"Accept-Encoding: gzip, br\r\n", t)

    def test_fills_rarely_repeat(self):
        # a kept answer finds its request again on a POST about once in 73 million
        rng = random.Random(2)
        posts = [ac.fill((REQ / "post_cl.raw").read_bytes(), rng) for _ in range(20000)]
        self.assertGreater(len(set(posts)), 19990)

    def test_sizes_as_sent(self):
        # benchmark.sh's input_bw counts a placeholder as wide as its max: the
        # bytes gcannon sends
        for name in ("get.raw", "post_cl.raw", "post_chunked.raw", "json-gzip-25.raw"):
            t = (REQ / name).read_bytes()
            sent = subprocess.run(["sed", "-E", r"s/\{RAND:[0-9]+:([0-9]+)\}/\1/g", str(REQ / name)],
                                  capture_output=True, check=True).stdout
            self.assertEqual(len(sent), len(ac.fill(t, random.Random(3))), name)

    def test_wrk_and_zrk_requests(self):
        plan = ac.Plan("json-tls", json_tls(8081))
        self.assertEqual(len(plan.templates), 7)
        self.assertEqual(plan.templates[0], b"GET /json/1?m=3 HTTP/1.1\r\nHost: localhost:8081\r\n\r\n")
        self.assertIsNone(plan.alpn)
        self.assertTrue(plan.per_request and plan.tls)
        plan = ac.Plan("static-tls", static_tls(8081))
        self.assertEqual(len(plan.templates), 20)
        self.assertIn(b"Accept-Encoding: br;q=1, gzip;q=0.8\r\n", plan.templates[0])
        # zrk's own request, as it sends it
        plan = ac.Plan("8gbit", gbit(8081))
        self.assertEqual(plan.templates[0], b"POST /echo HTTP/1.1\r\nHost: localhost:8081\r\n"
                         b"Content-Type: application/octet-stream\r\nUser-Agent: zrk\r\n"
                         b"Connection: keep-alive\r\nContent-Length: 10240\r\n\r\n" + ECHO_BODY)
        self.assertEqual(plan.alpn, ["http/1.1"])
        self.assertTrue(plan.vary_body)
        plan = ac.Plan("latency-10k", latency(8080))
        self.assertEqual(plan.templates, [b"GET /baseline11?a=1&b=2 HTTP/1.1\r\nHost: localhost:8080\r\n"
                                          b"User-Agent: zrk\r\nConnection: keep-alive\r\n\r\n"])
        self.assertEqual(plan.rate, 10)

    def test_echo_bodies_differ_from_the_generators(self):
        raw = ac.Plan("8gbit", gbit(8081)).templates[0]
        rng = random.Random(4)
        for _ in range(50):
            body = ac.parse_request(ac.vary_body(raw, rng))[3]
            self.assertEqual(len(body), 10240)
            self.assertEqual(sum(a != b for a, b in zip(body, ECHO_BODY)), ac.ECHO_CHANGES)

    def test_brotli_through_libbrotlidec(self):
        decompress = ac.libbrotlidec()
        if decompress is None:
            self.skipTest("no libbrotlidec here")
        for name in ("app.js", "manifest.json"):
            self.assertEqual(decompress((STATIC / (name + ".br")).read_bytes()), (STATIC / name).read_bytes())
        with self.assertRaises(ValueError):
            decompress((STATIC / "app.js.br").read_bytes()[:-10])


# ── The adapters ────────────────────────────────────────────────────────────

def adapter(tool, script, **env):
    harness = 'set -euo pipefail\nfail() { echo "FAIL $*" >&2; exit 3; }\nsource "$1"\n'
    return subprocess.run(["bash", "-c", harness + script, "test", str(TOOLS / tool)],
                          env={**os.environ, **env}, capture_output=True, text=True, check=False)


ENV = {"PORT": "8080", "H1TLS_PORT": "8081", "THREADS": "64", "REQUESTS_DIR": str(REQ),
       "GCANNON_CPUS": "0", "WRK": "wrk", "ZRK_CMD": "zrk"}


class AdapterTests(unittest.TestCase):
    def build(self, tool, line, **env):
        r = adapter(tool, line, **{**ENV, **env})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.splitlines()

    def test_checked_profiles_carry_the_marker(self):
        for endpoint, profile in (("", "baseline"), ("async", "async"), ("json-compressed", "json-comp"),
                                  ("async-db", "async-db"), ("fortunes", "fortunes")):
            with self.subTest(endpoint=endpoint):
                args = self.build("gcannon.sh", 'gcannon_build_args "%s" 4096 1 5s 10' % endpoint)
                self.assertEqual(args[:2], ["--check--", profile])
                # the checker reads its requests from what gcannon is given
                ac.Plan(profile, args[2:])
        for endpoint in ("json", "uneven-con", "ws-echo"):
            with self.subTest(endpoint=endpoint):
                args = self.build("gcannon.sh", 'nproc() { echo 4; }; gcannon_build_args "%s" 4096 1 5s 25' % endpoint,
                                  PROF_CPU="0-31,64-95")
                self.assertNotIn("--check--", args)
        for endpoint in ("json-tls", "static-tls"):
            args = self.build("wrk.sh", "wrk_build_args %s 4096 1 5s" % endpoint)
            self.assertEqual(args[:3], ["--check--", endpoint, "wrk"])
            ac.Plan(endpoint, args[2:])
        with tempfile.TemporaryDirectory() as d:
            for endpoint in ("latency-1m", "latency-10k", "8gbit"):
                args = self.build("zrk.sh", "zrk_build_args %s 1024 1 5s" % endpoint,
                                  ZRK_ECHO_BODY_FILE=os.path.join(d, "body.bin"))
                self.assertEqual(args[:3], ["--check--", endpoint, "zrk"])
                ac.Plan(endpoint, args[2:])

    def test_runs_go_under_the_checker(self):
        echo = 'timeout() { echo "$@"; }\nGCANNON_MODE=native GCANNON=gcannon SCRIPT_DIR=/s\n'
        out = self.build("gcannon.sh", echo + "ANSWER_SEED=77 gcannon_run --check-- baseline http://localhost:8080 -c 8\n"
                                              "gcannon_run --check-- async http://localhost:8080 -c 8\n")
        checked, plain = out
        self.assertRegex(checked, r"^45 taskset -c 0 python3 \S+/scripts/answer_checker.py --profile baseline "
                                  r"--min 20 -- taskset -c 0 env LD_LIBRARY_PATH=/usr/lib gcannon "
                                  r"http://localhost:8080 -c 8 --seed 77$")
        # only the templates with placeholders get a seed
        self.assertIn("--profile async ", plain)
        self.assertNotIn("--seed", plain)
        out = self.build("wrk.sh", echo + "wrk_run --check-- json-tls wrk -c 8 https://localhost:8081\n")
        self.assertRegex(out[0], r"^45 taskset -c 0 python3 \S+answer_checker.py --profile json-tls --min 20 -- "
                                 r"taskset -c 0 wrk -c 8 https://localhost:8081$")
        out = self.build("zrk.sh", echo + "zrk_run --check-- 8gbit zrk -c 8 https://localhost:8081/echo\n"
                                          "ZRK_CMD= zrk_run --check-- latency-1m zrk -c 8\n")
        self.assertRegex(out[0], r"^60 taskset -c 0 python3 \S+answer_checker.py --profile 8gbit --min 20 -- zrk -c 8")
        self.assertRegex(out[1], r"^60 taskset -c 0 python3 \S+ --profile latency-1m --min 20 -- taskset -c 0 zrk")

    def test_a_new_seed_every_round(self):
        out = self.build("gcannon.sh", 'timeout() { echo "$@"; }\nGCANNON_MODE=native GCANNON=gcannon\n'
                         "gcannon_run --check-- json-comp http://localhost:8080\n"
                         "gcannon_run --check-- json-comp http://localhost:8080\n")
        seeds = [line.rsplit(" ", 1)[1] for line in out]
        self.assertNotEqual(seeds[0], seeds[1])

    def test_held_connections_go_under_the_checker(self):
        r = adapter("gcannon.sh", 'timeout() { echo "$@"; }\nheld_conn_limits() { echo "2097152 96g"; }\n'
                    "GCANNON_MODE=native GCANNON=gcannon SCRIPT_DIR=/s CONN_RAMP_START=1024 CONN_RAMP_STEP=100000\n"
                    "CONN_RAMP_SETTLE=5 CONN_RAMP_TRIES=3 CONN_RAMP_WINDOW=10\n"
                    "_gcannon_hold_run connections-1m 1000000 250000 8080 60 32 --args-- http://127.0.0.1:8080/x\n",
                    **ENV)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"^\d+ taskset -c 0 python3 \S+answer_checker.py --profile connections-1m "
                                   r"--min 20 -- python3 /s/conn_hold.py --profile connections-1m ")

    def test_the_hackathon_is_not_checked(self):
        # scripts/hackathon/benchmark.sh runs gcannon_run and gcannon_parse with
        # a profile of its own, htcpcp
        out = self.build("gcannon.sh", 'timeout() { echo "$@"; }\nGCANNON_MODE=native GCANNON=gcannon\n'
                         "gcannon_run http://localhost:8080 --raw-dir /r/htcpcp --seed 2026 -c 8\n")
        self.assertNotIn("answer_checker", out[0])
        r = adapter("gcannon.sh", 'gcannon_parse htcpcp "$OUT"',
                    OUT="  80 requests in 1.00s, 80 responses\n  Status codes: 2xx=60, 3xx=0, 4xx=20, 5xx=0\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("status_4xx=20", r.stdout)


GCANNON_OUT = ("  1000 requests in 2.00s, 1000 responses\n  Status codes: 2xx=1000, 3xx=0, 4xx=0, 5xx=0\n"
               "  Latency  10.0us  20.0us  30.0us  40.0us\n")
ZRK_OUT = json.dumps({"achieved_rate": 9999.5, "requests": 199990, "rate_ratio": 0.99995, "duration_s": 20.0,
                      "latency_us": {"mean": 50.0, "p50": 40.0, "p99": 90.0, "p99_9": 120.0},
                      "status_codes": {"2xx": 199990}, "target_rate": 10000}, indent=2)
WRK_OUT = ("    Latency     1.87ms  713.84us  12.62ms   79.42%\n  100 requests in 2.00s, 1MB read\n"
           "Requests/sec:     50.00\nTransfer/sec:    500KB\n")
HOLD_OUT = json.dumps({"rps": 250000, "status_codes": {"2xx": 2500000}, "duration_s": 10, "connections_reached": 1000000})


class VerdictParseTests(unittest.TestCase):
    """The parsers read the verdict: ok, the run counts and is parsed as
    before; fail, it does not count; none, the output is parsed as it is."""

    def parse(self, tool, call, output):
        # in a command substitution, as run_one calls a parser
        r = adapter(tool, 'out=$(%s "$OUT") || exit $?; printf "%%s\\n" "$out"' % call, OUT=output, **ENV)
        return r.returncode, dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l), r.stderr

    def test_verdicts(self):
        ok = "\nANSWERCHECK ok p: 412 answers checked while the load ran, every one right"
        bad = "\nANSWERCHECK fail p: 2 of 300 answers checked while the load ran were wrong, first: x"
        for tool, call, out, key, want in (("gcannon.sh", 'gcannon_parse ""', GCANNON_OUT, "status_2xx", "1000"),
                                           ("gcannon.sh", "gcannon_parse connections-1m", HOLD_OUT,
                                            "connections_reached", "1000000"),
                                           ("wrk.sh", "wrk_parse json-tls", WRK_OUT, "bandwidth", "500KB"),
                                           ("zrk.sh", "zrk_parse latency-10k", ZRK_OUT, "p99_lat", "90.0us")):
            with self.subTest(call=call):
                code, keys, err = self.parse(tool, call, out + ok)
                self.assertEqual(code, 0, err)
                self.assertEqual(keys[key], want)
                self.assertIn("[answers] ok p: 412 answers checked", err)
                code, keys, err = self.parse(tool, call, out + bad)
                self.assertNotEqual(code, 0)
                self.assertIn("[answers] fail p: 2 of 300", err)
                code, keys, err = self.parse(tool, call, out)
                self.assertEqual((code, keys[key]), (0, want), err)

    def test_the_whole_run_against_a_server(self):
        # gcannon_run with a stand-in gcannon, the checker on a reference
        # server, and gcannon_parse reading the verdict
        server = Server()
        try:
            with tempfile.TemporaryDirectory() as d:
                fake = Path(d, "gcannon")
                fake.write_text("#!/bin/sh\nsleep 2.5\nprintf '%s'\n" % GCANNON_OUT.replace("%", "%%"))
                fake.chmod(0o755)
                cpu = str(min(os.sched_getaffinity(0)))
                script = ('out=$(gcannon_run --check-- baseline http://127.0.0.1:%d --raw %s -c 8)\n'
                          'gcannon_parse "" "$out"' % (server.port, BASELINE))
                r = adapter("gcannon.sh", script, GCANNON=str(fake), GCANNON_MODE="native", GCANNON_CPUS=cpu,
                            ANSWER_SEED="5")
        finally:
            server.close()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("status_2xx=1000", r.stdout)
        self.assertIn("[answers] baseline: placeholders from --seed 5", r.stderr)
        self.assertRegex(r.stderr, r"\[answers\] ok baseline: \d+ answers checked while the load ran, every one right")


if __name__ == "__main__":
    unittest.main()
