#!/usr/bin/env python3
"""Check the answers of the scored HTTP/1.1 profiles while the benchmark runs.

    answer_checker.py --profile NAME [--min N] -- <load generator command...>

Validation checks a server at rest. This checks it under the benchmark's own
load, on every scored HTTP/1.1 profile but json (scripts/json_checker.py
checks that one). While the generator runs, it sends the profile's own
requests, read from the generator's command line: gcannon's templates with
their placeholders filled the way gcannon fills them, the paths of wrk's Lua
script, zrk's request. They go out on connections of the checker's own, a few
dozen a second against the hundreds of thousands the generator sends, and
every answer is held to what validation accepts from that endpoint
(scripts/validate.sh), never more:

    /baseline11   the sum, as the last line of the body, as validate's check()
                  reads it
    /delay/{ms}   the body names the delay, and the answer took 70% of it at
                  least: validation asks 8 ms of the profile's 10, timed by curl
                  from before it connects, and the checker's connection is
                  already open
    /json/{n}     decoded as its Content-Encoding says, count and items
                  compared to data/dataset.json and total to
                  price * quantity * m
    /echo         the body sent, byte for byte; the request body is the
                  generator's with some of its bytes changed, so an answer
                  that does not come from the request cannot match
    /static/{f}   decoded, as long as the file in data/static
    /async-db     count equal to the limit, every item with its rating
                  score, tags and active flag
    /fortunes     the page validation looks for: the doctype, 201-210 rows,
                  the row added at request time, the escaped script, its size

An answer that is not 2xx is neither checked nor wrong: what such answers
cost a run is decided where every answer's status is counted.

The generator runs as a child; its stdout passes through, its stderr is left
alone. The last line on stdout is the verdict:

    ANSWERCHECK ok baseline: 412 answers checked while the load ran, every one right
    ANSWERCHECK fail json-comp: 2 of 160 answers checked while the load ran were wrong, first: ...

A run counts only with "ok": at least --min answers checked, and every one
right. The exit status is the generator's.
"""
import argparse
import ctypes
import ctypes.util
import gzip
import json
import os
import random
import re
import shlex
import socket
import ssl
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "data" / "dataset.json"
STATIC = ROOT / "data" / "static"
TIMEOUT = 10.0          # one answer under full load

# What runs each profile, at most how many checks a second, and over how many
# connections. A closed-loop profile can make one answer take seconds, so its
# checks spread over 32 connections to reach --min in a 5 s run; the paced
# profiles answer at once and hold their connections, and two do. latency-10k
# offers 10,000 requests a second, so it is checked ten times a second rather
# than forty: the checks stay a thousandth of the load there too.
PROFILES = {
    "baseline":       ("gcannon", 40, 32),      # baseline and limited-conn
    "async":          ("gcannon", 40, 32),
    "json-comp":      ("gcannon", 40, 32),
    "async-db":       ("gcannon", 40, 32),
    "fortunes":       ("gcannon", 40, 32),
    "connections-1m": ("gcannon", 40, 2),       # gcannon under scripts/conn_hold.py
    "json-tls":       ("wrk", 40, 32),
    "static-tls":     ("wrk", 40, 32),
    "latency-1m":     ("zrk", 40, 2),
    "latency-10k":    ("zrk", 10, 2),
    "8gbit":          ("zrk", 40, 2),
}

# How many bytes of an /echo body are changed from the generator's, at random
# places, so that a server telling the generator's body by a part of it still
# has to read all of it.
ECHO_CHANGES = 16


class Closed(Exception):
    """The server closed the connection before a whole answer."""


class Unchecked(Exception):
    """The checker cannot judge this answer (not the server's fault)."""


# ── The generator's requests ────────────────────────────────────────────────

def _value(cmd, *flags):
    """The argument after the last of these flags in the command, or None."""
    found = None
    for i, arg in enumerate(cmd[:-1]):
        if arg in flags:
            found = cmd[i + 1]
    return found


def _values(cmd, *flags):
    return [cmd[i + 1] for i, arg in enumerate(cmd[:-1]) if arg in flags]


def _target(cmd):
    """The URL the generator loads: its first http:// or https:// argument."""
    for arg in cmd:
        if arg.startswith(("http://", "https://")):
            return urlsplit(arg)
    raise ValueError("no http:// or https:// target in the generator's command")


def _host(url) -> bytes:
    """The Host header's value: the authority as the URL writes it, as wrk
    and zrk send it, and gcannon for a URL with a port."""
    return url.netloc.encode()


def _path(url) -> bytes:
    return (url.path or "/").encode() + (b"?" + url.query.encode() if url.query else b"")


class Plan:
    """What the checker sends, and how: the profile's requests as templates,
    the target, how many requests a connection carries (0 = no limit), and
    whether a connection keeps one template (gcannon) or each request takes
    the next (wrk's rotation)."""

    def __init__(self, profile, cmd):
        generator, self.rate, self.connections = PROFILES[profile]
        url = _target(cmd)
        self.profile, self.host, self.tls = profile, url.hostname, url.scheme == "https"
        self.port = url.port or (443 if self.tls else 80)
        self.alpn = None
        self.per_connection = 0
        self.per_request = False
        self.vary_body = False
        if generator == "gcannon":
            raw = _value(cmd, "--raw", "-R")
            if raw:
                self.templates = [Path(p).read_bytes() for p in raw.split(",")]
            else:
                # gcannon's URL mode
                self.templates = [b"GET %s HTTP/1.1\r\nHost: %s\r\n\r\n" % (_path(url), _host(url))]
            self.per_connection = int(_value(cmd, "-r") or 0)
        elif generator == "wrk":
            script = Path(_value(cmd, "-s", "--script")).read_text()
            paths = re.findall(r'"(/[^"]*)"', script)
            ae = re.search(r'ae_header\s*=\s*"([^"]*)"', script)
            extra = b"Accept-Encoding: %s\r\n" % ae.group(1).encode() if ae else b""
            self.templates = [b"GET %s HTTP/1.1\r\nHost: %s\r\n%s\r\n" % (p.encode(), _host(url), extra)
                              for p in paths]
            self.per_request = True
        else:   # zrk
            method = (_value(cmd, "-m", "--method") or "GET").encode()
            body = _value(cmd, "-b", "--body")
            if body is not None:
                body = Path(body[1:]).read_bytes() if body.startswith("@") else body.encode()
            head = b"%s %s HTTP/1.1\r\nHost: %s\r\n" % (method, _path(url), _host(url))
            head += b"".join(h.encode() + b"\r\n" for h in _values(cmd, "-H", "--header"))
            head += b"User-Agent: zrk\r\nConnection: keep-alive\r\n"
            if body is not None:
                head += b"Content-Length: %d\r\n" % len(body)
            self.templates = [head + b"\r\n" + (body or b"")]
            self.alpn = ["http/1.1"]
            self.vary_body = profile == "8gbit"
        if not self.templates:
            raise ValueError("no requests in the generator's command")
        for t in self.templates:
            path = urlsplit(parse_request(fill(t, random.Random(0)))[1].decode("latin-1")).path
            if not judge_for(path):
                raise ValueError("no check for %s" % path)


def fill(template: bytes, rng) -> bytes:
    """A template with every placeholder replaced as gcannon does: a random
    number of the placeholder's range, as wide as its largest."""
    def one(m):
        lo, hi = int(m.group(1)), int(m.group(2))
        return str(rng.randint(lo, hi)).zfill(len(m.group(2))).encode()
    return re.sub(rb"\{RAND:(\d+):(\d+)\}", one, template)


def vary_body(raw: bytes, rng) -> bytes:
    """The request with ECHO_CHANGES bytes of its body changed at random places."""
    head, sep, body = raw.partition(b"\r\n\r\n")
    if not body:
        return raw
    body = bytearray(body)
    for at in rng.sample(range(len(body)), min(ECHO_CHANGES, len(body))):
        body[at] = (body[at] + rng.randrange(1, 256)) % 256
    return head + sep + bytes(body)


def parse_request(raw: bytes):
    """One of the checker's own requests: (method, target, headers, body),
    the body taken out of its chunked framing if it has one."""
    head, _, rest = raw.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    method, target, _ = lines[0].split(b" ", 2)
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(b":")
        headers[name.strip().lower()] = value.strip()
    if b"chunked" in headers.get(b"transfer-encoding", b"").lower():
        body = bytearray()
        while True:
            size_line, _, rest = rest.partition(b"\r\n")
            size = int(size_line.split(b";")[0], 16)
            if size == 0:
                break
            body += rest[:size]
            rest = rest[size + 2:]
        return method, target, headers, bytes(body)
    return method, target, headers, rest[:int(headers.get(b"content-length", b"0"))]


# ── Answers ─────────────────────────────────────────────────────────────────

class Answer:
    def __init__(self, status, headers, body, keep):
        self.status, self.headers, self.body, self.keep = status, headers, body, keep


def _fill_to(sock, buf, need):
    while len(buf) < need:
        chunk = sock.recv(65536)
        if not chunk:
            raise Closed("closed inside an answer")
        buf += chunk


def _line(sock, buf) -> bytes:
    while b"\r\n" not in buf:
        chunk = sock.recv(65536)
        if not chunk:
            raise Closed("closed inside an answer")
        buf += chunk
    at = buf.index(b"\r\n")
    line = bytes(buf[:at])
    del buf[:at + 2]
    return line


def read_answer(sock, buf: bytearray, method: bytes) -> Answer:
    """One HTTP/1.1 response from sock, read as curl reads it: header names in
    any case, a body framed by chunked encoding (trailers too), by
    Content-Length, or by the connection's close, and interim 1xx answers
    skipped. buf carries what was read past the previous answer."""
    while True:
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                raise Closed("closed before an answer" if not buf else "closed inside the headers")
            buf += chunk
        at = buf.index(b"\r\n\r\n")
        head = bytes(buf[:at])
        del buf[:at + 4]
        lines = head.decode("latin-1").split("\r\n")
        version, status = lines[0].split(" ", 2)[:2]
        status = int(status)
        if 100 <= status < 200 and status != 101:
            continue
        break
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        name, value = name.strip().lower(), value.strip()
        if name in headers and name != "content-length":
            value = headers[name] + ", " + value        # a repeated field is one list
        headers[name] = value
    tokens = [t.strip().lower() for t in headers.get("connection", "").split(",")]
    keep = ("keep-alive" in tokens) if version == "HTTP/1.0" else ("close" not in tokens)
    codings = [c.strip().lower() for c in headers.get("transfer-encoding", "").split(",") if c.strip()]
    if method == b"HEAD" or status in (204, 304):
        body = b""
    elif codings and codings[-1] == "chunked":
        body = bytearray()
        while True:
            size = int(_line(sock, buf).split(b";")[0].strip(), 16)
            if size == 0:
                while _line(sock, buf):     # trailers, up to the empty line
                    pass
                break
            _fill_to(sock, buf, size + 2)
            body += buf[:size]
            del buf[:size + 2]
        body = bytes(body)
    elif "content-length" in headers:
        n = int(headers["content-length"])
        _fill_to(sock, buf, n)
        body = bytes(buf[:n])
        del buf[:n]
    else:
        # no framing: the body runs to the connection's close
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
        body = bytes(buf)
        del buf[:]
        keep = False
    return Answer(status, headers, body, keep)


def libbrotlidec():
    """libbrotlidec's decompress (libbrotli1, the library curl decodes br
    with), or None if it is not installed."""
    name = ctypes.util.find_library("brotlidec")
    if not name:
        return None
    fn = ctypes.CDLL(name).BrotliDecoderDecompress
    fn.argtypes = [ctypes.c_size_t, ctypes.c_char_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_char_p]
    fn.restype = ctypes.c_int

    def decompress(blob):
        # one shot: it succeeds (1) or not, whatever the reason, so a stream
        # that fails into 4 MiB is tried once more into 64
        for size in (4 << 20, 64 << 20):
            out = ctypes.create_string_buffer(size)
            n = ctypes.c_size_t(size)
            if fn(len(blob), blob, ctypes.byref(n), out) == 1:
                return out.raw[:n.value]
        raise ValueError("not a whole brotli stream")
    return decompress


_brotli = None


def unbrotli(data: bytes) -> bytes:
    """Brotli, with the python3-brotli module if there is one, else
    libbrotlidec."""
    global _brotli
    if _brotli is None:
        try:
            import brotli
            _brotli = brotli.decompress
        except ImportError:
            _brotli = libbrotlidec() or False
    if _brotli is False:
        raise Unchecked("a br answer, and no brotli decoder here (python3-brotli or libbrotli1)")
    try:
        return _brotli(data)
    except Unchecked:
        raise
    except Exception as e:
        raise ValueError("not a whole brotli stream (%s)" % e)


def decoded(answer: Answer) -> bytes:
    """The body with its Content-Encoding undone, last applied first."""
    body = answer.body
    for coding in reversed([c.strip().lower() for c in answer.headers.get("content-encoding", "").split(",")]):
        if coding in ("", "identity"):
            continue
        if coding in ("gzip", "x-gzip"):
            try:
                body = gzip.decompress(body)
            except (OSError, EOFError, zlib.error) as e:
                raise ValueError("not a whole gzip stream (%s)" % e)
        elif coding == "deflate":
            try:
                body = zlib.decompress(body)
            except zlib.error:
                try:
                    body = zlib.decompress(body, -15)
                except zlib.error as e:
                    raise ValueError("not a whole deflate stream (%s)" % e)
        elif coding == "br":
            body = unbrotli(body)
        else:
            raise ValueError("Content-Encoding %r, which the request did not offer" % coding)
    return body


# ── What validation accepts, endpoint by endpoint ──────────────────────────

def _short(b) -> str:
    return " ".join(repr(b[:80] if isinstance(b, (bytes, str)) else b).split())


def _query(target):
    return {k: v[0] for k, v in parse_qs(urlsplit(target).query).items()}


def check_baseline(req, answer, elapsed):
    """validate.sh's check(): curl's output with its trailing newlines
    stripped, and its last line is the sum."""
    method, target, _, body = req
    q = _query(target)
    want = int(q["a"]) + int(q["b"]) + (int(body) if method == "POST" else 0)
    text = answer.body.rstrip(b"\n")
    if not text or text.rsplit(b"\n", 1)[-1] != str(want).encode():
        return "the sum is %d, the answer %s" % (want, _short(answer.body))
    return None


def check_delay(req, answer, elapsed):
    """validate.sh's check_delay(): the body's last line names the delay, and
    the answer took 70% of it at least. Validation asks 8 ms of 10, as curl
    times it from before it connects; the checker's connection is open
    already, so its time lacks the connect, and the floor leaves room for it."""
    ms = int(urlsplit(req[1]).path.rsplit("/", 1)[1])
    if answer.body.split(b"\n")[-1] != str(ms).encode():
        return "the body is %s" % _short(answer.body)
    if elapsed < 0.7 * ms / 1000:
        return "answered in %.2f ms, short of the %d ms it was asked to wait" % (elapsed * 1000, ms)
    return None


_dataset = None


def check_json(req, answer, elapsed):
    """validate.sh's json-comp and json-tls check: count, the full item
    schema, the first count items of data/dataset.json unchanged and total =
    price * quantity * m - on the body decoded as its Content-Encoding says."""
    global _dataset
    if _dataset is None:
        _dataset = json.loads(DATASET.read_bytes())
    want = int(urlsplit(req[1]).path.rstrip("/").rsplit("/", 1)[1])
    m = int(_query(req[1])["m"])
    try:
        d = json.loads(decoded(answer))
        count, items = d.get("count", 0), d.get("items", [])

        def shaped(it):
            r = it.get("rating")
            return ("id" in it and "name" in it and "category" in it and "price" in it
                    and "quantity" in it and "total" in it
                    and isinstance(it.get("tags"), list) and isinstance(it.get("active"), bool)
                    and isinstance(r, dict) and "score" in r and "count" in r)
        if str(count) != str(want):
            return "count is %s" % _short(count)
        if not items or not all(shaped(it) for it in items):
            return "an item lacks a field of the schema"
        if len(items) != want:
            return "%d items" % len(items)
        for i, (got, src) in enumerate(zip(items, _dataset[:want])):
            if (got.get("id") != src["id"] or got.get("name") != src["name"]
                    or got.get("category") != src["category"] or got.get("price") != src["price"]
                    or got.get("quantity") != src["quantity"] or got.get("active") != src["active"]
                    or got.get("tags") != src["tags"]
                    or got.get("total") != src["price"] * src["quantity"] * m):
                return "item %d is not the dataset's with total = price * quantity * %d" % (i, m)
    except Unchecked:
        raise
    except (ValueError, AttributeError, TypeError) as e:
        return "the body is not the JSON asked for (%s)" % _short(str(e))
    return None


def check_echo(req, answer, elapsed):
    """The 8gbit check: the body sent, byte for byte."""
    if answer.body != req[3]:
        return "%d bytes back for %d sent, not the same bytes" % (len(answer.body), len(req[3]))
    return None


def check_static(req, answer, elapsed):
    """validate.sh's static-tls check: the body, decoded, as long as the file."""
    name = urlsplit(req[1]).path[len("/static/"):]
    size = (STATIC / name).stat().st_size
    try:
        got = len(decoded(answer))
    except ValueError as e:
        return str(e)
    if got != size:
        return "%d bytes for a file of %d" % (got, size)
    return None


def check_async_db(req, answer, elapsed):
    """validate.sh's async-db check: count is the limit, and every item has
    its rating score, tags and active flag."""
    limit = _query(req[1])["limit"]
    try:
        d = json.loads(answer.body)
        count, items = d.get("count", 0), d.get("items", [])
        ok = (bool(items) and all("rating" in it and "score" in it["rating"] for it in items)
              and all(isinstance(it.get("tags"), list) for it in items)
              and all(isinstance(it.get("active"), bool) for it in items))
    except (ValueError, AttributeError, TypeError) as e:
        return "the body is not the JSON asked for (%s)" % _short(str(e))
    if str(count) != limit:
        return "count is %s for a limit of %s" % (_short(count), limit)
    if not ok:
        return "an item lacks its rating score, tags or active flag"
    return None


def check_fortunes(req, answer, elapsed):
    """validate.sh's fortunes check, on the page as curl's $(...) holds it."""
    page = answer.body.rstrip(b"\n")
    low = page.lower()
    rows = low.count(b"<tr")
    chars = len(page.decode("utf-8", "replace"))
    if b"<!doctype html>" not in low:
        return "no <!DOCTYPE html>"
    if not 201 <= rows <= 210:
        return "%d rows" % rows
    if b"Additional fortune added at request time." not in page:
        return "no row added at request time"
    if b"&lt;script&gt;" not in page or b"<script>alert" in page:
        return "the <script> of row 11 is not escaped"
    if not (18432 <= len(page) <= 65536 or 18432 <= chars <= 65536):
        return "%d bytes" % len(page)
    return None


def judge_for(path: str):
    if path == "/baseline11":
        return check_baseline
    if re.fullmatch(r"/delay/\d+", path):
        return check_delay
    if re.fullmatch(r"/json/\d+", path):
        return check_json
    if path == "/echo":
        return check_echo
    if path.startswith("/static/"):
        return check_static
    if path == "/async-db":
        return check_async_db
    if path == "/fortunes":
        return check_fortunes
    return None


# ── The checks ──────────────────────────────────────────────────────────────

class Checker:
    def __init__(self, plan: Plan, delay: float):
        self.plan, self.delay = plan, delay
        self.gap = plan.connections / plan.rate      # each connection's pace
        self.checked = self.wrong = self.errors = self.not_2xx = 0
        self.first = {}                              # the first of each kind, said in the verdict
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.started = threading.Event()
        self.socks = [None] * plan.connections
        # an IPv4 address first, as gcannon resolves the host
        found = socket.getaddrinfo(plan.host, plan.port, type=socket.SOCK_STREAM)
        self.addr = sorted(found, key=lambda a: a[0] != socket.AF_INET)[0][4][:2]
        self.tls = None
        if plan.tls:
            self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self.tls.check_hostname = False
            self.tls.verify_mode = ssl.CERT_NONE
            if plan.alpn:
                self.tls.set_alpn_protocols(plan.alpn)

    def connect(self):
        sock = socket.create_connection(self.addr, timeout=TIMEOUT)
        sock.settimeout(TIMEOUT)
        if self.tls:
            sock = self.tls.wrap_socket(sock, server_hostname=self.plan.host)
        return sock

    def note(self, kind, text):
        """Count one answer wrong, not 2xx, or not judged for an error."""
        with self.lock:
            setattr(self, kind, getattr(self, kind) + 1)
            self.first.setdefault(kind, " ".join(str(text).split())[:400])

    def one(self, sock, buf, rng, template) -> bool:
        raw = fill(template, rng)
        if self.plan.vary_body:
            raw = vary_body(raw, rng)
        method, target, headers, body = parse_request(raw)
        req = (method.decode(), target.decode("latin-1"), headers, body)
        started = time.monotonic()
        sock.sendall(raw)
        answer = read_answer(sock, buf, method)
        elapsed = time.monotonic() - started
        if self.stop.is_set():
            return False
        what = "%s %s" % (req[0], req[1])
        if not 200 <= answer.status < 300:
            self.note("not_2xx", "%s: %d" % (what, answer.status))
            return answer.keep
        try:
            problem = judge_for(urlsplit(req[1]).path)(req, answer, elapsed)
        except Unchecked as e:
            self.note("errors", "%s: %s" % (what, e))
            return answer.keep
        with self.lock:
            self.checked += 1
        if problem:
            self.note("wrong", "%s: %s" % (what, problem))
        return answer.keep

    def run(self, i):
        """One connection's checks: connection i starts on template i, as
        gcannon's connection i does, and moves to the next when it reconnects
        (or, under wrk's rotation, on every request)."""
        rng = random.Random(int.from_bytes(os.urandom(8), "big"))
        templates, n = self.plan.templates, len(self.plan.templates)
        at = i
        if self.stop.wait(self.delay + i / self.plan.rate):
            return
        self.started.set()
        while not self.stop.is_set():
            sock = None
            try:
                sock = self.connect()
                self.socks[i] = sock
                buf = bytearray()
                sent = 0
                while not self.stop.is_set():
                    started = time.monotonic()
                    keep = self.one(sock, buf, rng, templates[at % n])
                    sent += 1
                    if self.plan.per_request:
                        at += 1
                    if not keep or (self.plan.per_connection and sent >= self.plan.per_connection):
                        break
                    self.stop.wait(max(0.0, self.gap - (time.monotonic() - started)))
            except Exception as e:      # the connection, the answer's framing, or a bug here
                if self.stop.is_set():
                    return
                self.note("errors", "%s: %s" % (type(e).__name__, e))
                self.stop.wait(0.2)
            finally:
                self.socks[i] = None
                if sock is not None:
                    sock.close()
            if not self.plan.per_request:
                at += 1

    def start(self):
        self.threads = [threading.Thread(target=self.run, args=(i,), daemon=True)
                        for i in range(self.plan.connections)]
        for t in self.threads:
            t.start()

    def finish(self):
        """Stop, and drop the checks still waiting on an answer: the load they
        ran under is over."""
        self.stop.set()
        for sock in list(self.socks):
            if sock is not None:
                try:
                    # the plain socket's shutdown, under a TLS one too: it
                    # wakes the thread reading without touching its TLS state
                    socket.socket.shutdown(sock, socket.SHUT_RDWR)
                except OSError:
                    pass
        deadline = time.monotonic() + 2
        for t in self.threads:
            t.join(max(0.0, deadline - time.monotonic()))

    def verdict(self, least: int, output: bytes = b"") -> str:
        p = self.plan.profile
        aside = []
        if self.not_2xx:
            aside.append("%d not 2xx, first %s" % (self.not_2xx, self.first["not_2xx"]))
        if self.errors:
            aside.append("%d errors, first %s" % (self.errors, self.first["errors"]))
        aside = " (not judged: %s)" % "; ".join(aside) if aside else ""
        if self.wrong:
            return ("ANSWERCHECK fail %s: %d of %d answers checked while the load ran were wrong, first: %s"
                    % (p, self.wrong, self.checked, self.first["wrong"]))
        if self.checked < least:
            why = "" if self.started.is_set() else "; the generator stopped before the checks began"
            if b"Usage: gcannon" in output:
                why += "; gcannon printed its usage (the placeholders and --seed need gcannon >= 0.15.0)"
            return ("ANSWERCHECK fail %s: only %d answers checked while the load ran, fewer than %d%s%s"
                    % (p, self.checked, least, aside, why))
        return "ANSWERCHECK ok %s: %d answers checked while the load ran, every one right%s" % (p, self.checked, aside)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True, choices=sorted(PROFILES))
    ap.add_argument("--min", type=int, default=20, help="answers to check, at least, for the run to count")
    ap.add_argument("--rate", type=float, help="checks a second, at most (the profile's by default)")
    ap.add_argument("--connections", type=int, help="the checker's connections (the profile's by default)")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds after the generator starts")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("give the load generator's command after --")

    checker = None
    try:
        plan = Plan(a.profile, cmd)
        plan.rate = a.rate or plan.rate
        plan.connections = a.connections or plan.connections
        checker = Checker(plan, a.delay)
    except (OSError, ValueError, TypeError, IndexError) as e:
        verdict = "ANSWERCHECK fail %s: the checker could not read the generator's requests (%s): %s" % (
            a.profile, " ".join(str(e).split())[:300], shlex.join(cmd)[:300])

    generator = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    out = []
    reader = threading.Thread(target=lambda: out.append(generator.stdout.read()), daemon=True)
    reader.start()
    try:
        if checker:
            checker.start()
        code = generator.wait()
    finally:
        if checker:
            checker.finish()
        reader.join()
        output = out[0] if out else b""
        if checker:
            verdict = checker.verdict(a.min, output)
        sys.stdout.buffer.write(output)
        sys.stdout.write("\n" + verdict + "\n")
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main())
