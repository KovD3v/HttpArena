#!/usr/bin/env python3
"""HTCPCP (RFC 2324) for the December Hackathon: the answer every request must get,
the requests gcannon sends, and the checks an entry has to pass.

    htcpcp.py requests <dir> [--seed N] [--count N]   write gcannon's templates; prints the
                                                       share of them that answer 4xx
    htcpcp.py validate [--port 8080] [--quick]         check a running entry against every rule

The rules are the ones on https://http-arena.com/hackathon/ (site/data/hackathon.md).
Standard library only: the bench host and GitHub's runners run it as it is.
"""

import argparse
import random
import socket
import sys
from pathlib import Path

# RFC 2324, section 2.2.2.1: the additions a pot knows, in the RFC's order
MENU = ["Cream", "Half-and-half", "Whole-milk", "Part-Skim", "Skim", "Non-Dairy",
        "Vanilla", "Almond", "Raspberry", "Chocolate",
        "Whisky", "Rum", "Kahlua", "Aquavit"]
ALCOHOL = {"Whisky", "Rum", "Kahlua", "Aquavit"}
# Names a request may ask for that are not on the menu. Sugar is first: the RFC mentions
# sweeteners but never names one.
OFF_MENU = ["Sugar", "Ketchup", "Honey", "Cinnamon", "Salt", "Oat-milk", "Stevia", "Maple"]
# RFC 2324, section 3: the coffee URI schemes, byte for byte, mistakes included
SCHEMES = ["koffie", "q%C3%A6hv%C3%A6", "%D9%82%D9%87%D9%88%D8%A9", "akeita", "koffee",
           "kahva", "kafe", "caf%C3%E8", "%E5%92%96%E5%95%A1", "kava", "k%C3%A1va", "kaffe",
           "coffee", "kafo", "kohv", "kahvi", "%4Baffee", "%CE%BA%CE%B1%CF%86%CE%AD",
           "%E0%A4%95%E0%A5%8C%E0%A4%AB%E0%A5%80", "%E3%82%B3%E3%83%BC%E3%83%92%E3%83%BC",
           "%EC%BB%A4%ED%94%BC", "%D0%BA%D0%BE%D1%84%D0%B5", "%E0%B8%81%E0%B8%B2%E0%B9%81%E0%B8%9F"]
CONTENT_TYPES = ["message/coffeepot", "application/coffee-pot-command"]
HOST = "localhost:8080"


# ── The answer ───────────────────────────────────────────────────────────────

def pot_of(target):
    """The pot a request-target names: /pot-N, or <coffee-scheme>://<host>/pot-N."""
    if not target.startswith("/"):
        scheme, sep, rest = target.partition("://")
        if not sep or scheme not in SCHEMES:
            raise ValueError("not a coffee URI: %r" % target)
        target = rest[rest.index("/"):]
    if not target.startswith("/pot-") or not target[5:].isdigit():
        raise ValueError("not a pot: %r" % target)
    return int(target[5:])


def additions(header):
    """Accept-Additions as [(name, q)], in the order they were asked for."""
    out = []
    for item in (header or "").split(","):
        if not item.strip():
            continue
        name, *params = [p.strip() for p in item.split(";")]
        q = 1.0
        for p in params:
            k, _, v = p.partition("=")
            if k.strip().lower() == "q":
                q = float(v.strip())
        out.append((name, q))
    return out


def answer(target, body, accept_additions=None):
    """(status, Safe header or None, body) for a request; BREW and POST, and both
    content types, are answered alike."""
    if pot_of(target) == 0:
        return 418, None, "short and stout"
    adds = additions(accept_additions)
    if any(name not in MENU for name, _ in adds):
        return 406, None, ", ".join(MENU)
    safe = "no" if any(name in ALCOHOL and q > 0 for name, q in adds) else "if-user-awake"
    if body == "stop":
        return 200, safe, "stopped"
    wanted = [name for name, q in sorted(adds, key=lambda a: -a[1]) if q > 0]   # sorted() is stable
    return 200, safe, ", ".join(wanted) or "black"


def request(method, target, content_type, body, accept_additions=None):
    lines = ["%s %s HTTP/1.1" % (method, target), "Host: " + HOST, "Content-Type: " + content_type]
    if accept_additions is not None:
        lines.append("Accept-Additions: " + accept_additions)
    lines.append("Content-Length: %d" % len(body.encode()))
    return ("\r\n".join(lines) + "\r\n\r\n" + body).encode()


# ── Requests: concrete ones for the checks, templates for gcannon ────────────

def _additions_header(rnd, names, q):
    """An Accept-Additions value for names; q(rnd) gives one weight's text, or None for none.
    The spacing around , and ; varies, as the rules allow."""
    items = []
    for name in names:
        w = q(rnd)
        if w is None:
            items.append(name)
        else:
            items.append(name + rnd.choice([";q=", "; q=", " ;q="]) + w)
    return rnd.choice([", ", ",", " , "]).join(items)


def _shape(rnd, kind):
    """One request's shape: kind is "coffee" (200), "teapot" (418) or "off-menu" (406)."""
    method = "POST" if rnd.random() < 0.25 else "BREW"
    content_type = CONTENT_TYPES[1] if rnd.random() < 0.25 else CONTENT_TYPES[0]
    body = "stop" if rnd.random() < 0.15 else "start"
    names = rnd.sample(MENU, rnd.randint(0, 4))
    if kind == "off-menu":
        names.insert(rnd.randint(0, len(names)), rnd.choice(OFF_MENU))
    scheme = rnd.choice(SCHEMES) if rnd.random() < 0.4 else None
    return method, content_type, body, names, scheme


def concrete(rnd, kind):
    """A request with every value filled in, and the answer it must get."""
    method, content_type, body, names, scheme = _shape(rnd, kind)
    pot = "0" if kind == "teapot" else str(rnd.randint(1, 9))
    target = ("%s://%s/pot-%s" % (scheme, HOST, pot)) if scheme else "/pot-" + pot
    weights = lambda r: r.choice([None, None, "1", "0", "0.%d" % r.randint(0, 9), "0.%02d" % r.randint(0, 99)])
    header = _additions_header(rnd, names, weights) if names or rnd.random() < 0.5 else None
    return request(method, target, content_type, body, header), answer(target, body, header)


def template(rnd, kind):
    """A gcannon template: the pot and the weights are placeholders, drawn on every request
    (from --seed, so every run sends the same values)."""
    method, content_type, body, names, scheme = _shape(rnd, kind)
    pot = "0" if kind == "teapot" else "{RAND:1:9}"
    target = ("%s://%s/pot-%s" % (scheme, HOST, pot)) if scheme else "/pot-" + pot
    weights = lambda r: r.choice([None, "0.{RAND:0:9}", "0.{RAND:0:9}"])
    header = _additions_header(rnd, names, weights) if names or rnd.random() < 0.5 else None
    return request(method, target, content_type, body, header)


def kinds(count):
    """Every eighth request goes to the teapot and every eighth asks for something off the menu."""
    return ["teapot" if i % 8 == 0 else "off-menu" if i % 8 == 1 else "coffee" for i in range(count)]


def write_requests(out, seed, count):
    """Write the templates as out/NNNN.raw, replacing what is there; return the share that
    answers 4xx."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.raw"):
        old.unlink()
    rnd = random.Random(seed)
    ks = kinds(count)
    for i, kind in enumerate(ks):
        (out / ("%04d.raw" % i)).write_bytes(template(rnd, kind))
    return sum(k != "coffee" for k in ks) / count


# ── The checks ───────────────────────────────────────────────────────────────

class Client:
    """One keep-alive connection; reopened when the server closes it."""

    def __init__(self, port, timeout=5.0):
        self.port, self.timeout, self.sock, self.buf = port, timeout, None, b""

    def _recv(self):
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("the server closed the connection before answering")
        self.buf += chunk

    def _line(self):
        while b"\r\n" not in self.buf:
            self._recv()
        line, self.buf = self.buf.split(b"\r\n", 1)
        return line

    def _take(self, n):
        while len(self.buf) < n:
            self._recv()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, raw):
        """(status, {header: value}, body) for one request."""
        for attempt in (0, 1):
            if self.sock is None:
                self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=self.timeout)
                self.buf = b""
            try:
                self.sock.sendall(raw)
                return self._response()
            except (ConnectionError, BrokenPipeError):
                self.close()
                if attempt:
                    raise
        raise AssertionError("unreachable")

    def _response(self):
        status_line = self._line().decode("latin-1")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or not parts[0].startswith("HTTP/1.") or not parts[1].isdigit():
            raise ValueError("not an HTTP/1.1 status line: %r" % status_line)
        headers = {}
        while True:
            line = self._line().decode("latin-1")
            if not line:
                break
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        if "chunked" in headers.get("transfer-encoding", "").lower():
            body = b""
            while True:
                size = int(self._line().split(b";")[0].strip(), 16)
                if size == 0:
                    while self._line():
                        pass
                    break
                body += self._take(size)
                self._take(2)
        elif "content-length" in headers:
            body = self._take(int(headers["content-length"]))
        else:
            # no length: the body runs to the close
            try:
                while True:
                    self._recv()
            except ConnectionError:
                pass
            body, self.buf = self.buf, b""
            self.close()
        if headers.get("connection", "").lower() == "close":
            self.close()
        return int(parts[1]), headers, body.decode("utf-8", "replace")

    def close(self):
        if self.sock is not None:
            self.sock.close()
        self.sock = None


def fixed_checks(quick):
    """(name, request, expected answer) for every rule on the page."""
    ex = "Skim;q=0.5, Whisky, Vanilla;q=0.8"
    out = [
        ("BREW: additions by q, alcohol is not safe", ("BREW", "/pot-3", CONTENT_TYPES[0], "start", ex)),
        ("POST is answered like BREW", ("POST", "/pot-3", CONTENT_TYPES[0], "start", ex)),
        ("application/coffee-pot-command is accepted", ("BREW", "/pot-3", CONTENT_TYPES[1], "start", ex)),
        ("no Accept-Additions: black", ("BREW", "/pot-4", CONTENT_TYPES[0], "start", None)),
        ("stop", ("BREW", "/pot-5", CONTENT_TYPES[0], "stop", "Cream")),
        ("q=0 is left out", ("BREW", "/pot-6", CONTENT_TYPES[0], "start", "Cream;q=0, Almond")),
        ("alcohol at q=0 is safe", ("BREW", "/pot-6", CONTENT_TYPES[0], "start", "Whisky;q=0, Skim")),
        ("equal weights keep their order", ("BREW", "/pot-7", CONTENT_TYPES[0], "start", "Rum;q=0.5, Cream;q=0.5")),
        ("spaces around , and ;", ("BREW", "/pot-8", CONTENT_TYPES[0], "start", "Cream ; q=0.3 ,  Raspberry")),
        ("406 for a name off the menu", ("BREW", "/pot-1", CONTENT_TYPES[0], "start", "Ketchup")),
        ("406 for sugar", ("BREW", "/pot-1", CONTENT_TYPES[0], "start", "Sugar;q=0.9, Cream")),
        ("418: pot-0 is a teapot", ("BREW", "/pot-0", CONTENT_TYPES[0], "start", None)),
        ("418 comes before 406", ("BREW", "/pot-0", CONTENT_TYPES[0], "start", "Ketchup")),
        ("a coffee URI can name the teapot", ("BREW", "koffie://%s/pot-0" % HOST, CONTENT_TYPES[0], "start", "Cream")),
    ]
    schemes = SCHEMES if not quick else ["coffee", "%4Baffee", "caf%C3%E8", "%E5%92%96%E5%95%A1"]
    for s in schemes:
        out.append(("coffee scheme %s" % s, ("BREW", "%s://%s/pot-2" % (s, HOST), CONTENT_TYPES[0], "start", "Vanilla;q=0.4, Rum")))
    return [(name, request(*r), answer(r[1], r[3], r[4])) for name, r in out]


def random_checks(count, seed):
    rnd = random.Random(seed)
    return [("random request %d" % (i + 1),) + concrete(rnd, kind)
            for i, kind in enumerate(rnd.choice(kinds(8)) for _ in range(count))]


def verdict(got, want):
    """None when the answer is right, else what is wrong with it."""
    status, headers, body = got
    w_status, w_safe, w_body = want
    if status != w_status:
        return "status %d, want %d" % (status, w_status)
    if not headers.get("content-type", "").lower().startswith("text/plain"):
        return "Content-Type %r, want text/plain" % headers.get("content-type", "")
    if w_safe is not None and headers.get("safe") != w_safe:
        return "Safe %r, want %r" % (headers.get("safe"), w_safe)
    if body != w_body:
        return "body %r, want %r" % (body, w_body)
    return None


def validate(port, quick, seed):
    checks = fixed_checks(quick) + random_checks(40 if quick else 400, seed)
    client, failed = Client(port), 0
    for name, raw, want in checks:
        try:
            why = verdict(client.send(raw), want)
        except Exception as exc:                       # a crash, a hang, a malformed answer
            why = "%s: %s" % (type(exc).__name__, exc)
            client.close()
        if why:
            failed += 1
            print("[FAIL] %s: %s\n       request: %r" % (name, why, raw.decode("latin-1")))
        elif not name.startswith("random"):
            print("[PASS] %s" % name)
    client.close()
    print("htcpcp: %d of %d checks passed" % (len(checks) - failed, len(checks)))
    return failed == 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("requests", help="write gcannon's templates")
    r.add_argument("dir")
    r.add_argument("--seed", type=int, default=2026)
    r.add_argument("--count", type=int, default=256)
    v = sub.add_parser("validate", help="check a running entry")
    v.add_argument("--port", type=int, default=8080)
    v.add_argument("--quick", action="store_true", help="fewer checks, for the benchmark's gate")
    v.add_argument("--seed", type=int, default=None, help="the random checks' seed (default: a new one)")
    a = ap.parse_args(argv)
    if a.cmd == "requests":
        print("%.4f" % write_requests(a.dir, a.seed, a.count))
        return 0
    seed = a.seed if a.seed is not None else random.randrange(2 ** 32)
    return 0 if validate(a.port, a.quick, seed) else 1


if __name__ == "__main__":
    sys.exit(main())
