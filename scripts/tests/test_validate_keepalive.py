"""scripts/validate-keepalive.py, churn's check that a server keeps a session's
connection open, against small servers that keep it, time it out, limit its
requests, answer with Connection: close, and so on. The check's 30 s idle is
shortened to IDLE seconds here."""

import pathlib
import socket
import socketserver
import subprocess
import sys
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/validate-keepalive.py"

IDLE = 1.0
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nContent-Type: text/plain\r\n\r\n55"
CHUNKED = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n55\r\n0\r\n\r\n"
CLOSE = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\n55"
UNSIZED = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n55"


class Handler(socketserver.BaseRequestHandler):
    """Answers GETs as the server's mode says. idle_close: seconds after a
    request's arrival with no new one before the server closes (None = never);
    limit: requests answered before it closes; after_idle: what it sends once
    that idle time is up, before closing."""

    def handle(self):
        mode = self.server.mode
        sock, buf, served, arrival = self.request, b"", 0, 0.0
        while True:
            while b"\r\n\r\n" not in buf:
                if mode.get("idle_close") is not None and served:
                    sock.settimeout(max(arrival + mode["idle_close"] - time.monotonic(), 0.001))
                try:
                    data = sock.recv(65536)
                except socket.timeout:
                    if mode.get("after_idle"):
                        sock.sendall(mode["after_idle"])
                    sock.close()
                    return
                if not data:
                    return
                buf += data
                got = time.monotonic()
            _, buf = buf.split(b"\r\n\r\n", 1)
            arrival = got
            served += 1
            sock.sendall(mode.get("answer", OK))
            if mode.get("answer") in (CLOSE, UNSIZED) or served == mode.get("limit"):
                sock.close()
                return


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(**mode):
    srv = Server(("127.0.0.1", 0), Handler)
    srv.mode = mode
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def check(srv, requests=200):
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "127.0.0.1", str(srv.server_address[1]),
                          str(requests), str(IDLE)], capture_output=True, text=True, timeout=60)
    srv.shutdown()
    srv.server_close()
    return out.returncode, out.stdout.strip()


class KeepAliveCheck(unittest.TestCase):
    def test_kept_open_passes(self):
        code, out = check(serve())
        self.assertEqual((code, out), (0, ""))

    def test_chunked_answers_pass(self):
        code, out = check(serve(answer=CHUNKED))
        self.assertEqual((code, out), (0, ""))

    def test_timer_of_exactly_the_idle_from_the_arrival_passes(self):
        # the check counts from its send, which comes before the arrival
        code, out = check(serve(idle_close=IDLE))
        self.assertEqual((code, out), (0, ""))

    def test_short_idle_timeout_fails(self):
        code, out = check(serve(idle_close=IDLE / 4))
        self.assertEqual(code, 1)
        self.assertRegex(out, r"^the server closed the connection after 0\.[23]s idle, under the 1s it has to keep it$")

    def test_408_on_idle_fails(self):
        code, out = check(serve(idle_close=IDLE / 4, after_idle=b"HTTP/1.1 408 Request Timeout\r\nContent-Length: 0\r\n\r\n"))
        self.assertEqual(code, 1)
        self.assertIn("sent 'HTTP/1.1 408 Request Timeout' unasked after 0.", out)

    def test_request_limit_fails(self):
        code, out = check(serve(limit=100))
        self.assertEqual((code, out), (1, "the server closed the connection at request 101 of 200"))

    def test_connection_close_fails(self):
        code, out = check(serve(answer=CLOSE))
        self.assertEqual((code, out), (1, "request 1 of 200 was answered with Connection: close"))

    def test_answer_without_a_length_fails(self):
        code, out = check(serve(answer=UNSIZED))
        self.assertEqual(code, 1)
        self.assertEqual(out, "request 1 of 200 was answered with neither Content-Length nor chunked, "
                              "so its body ends with the connection")

    def test_nothing_listening_fails(self):
        srv = serve()
        port = srv.server_address[1]
        srv.shutdown()
        srv.server_close()
        out = subprocess.run([sys.executable, "-I", str(SCRIPT), "127.0.0.1", str(port), "200", str(IDLE)],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 1)
        self.assertTrue(out.stdout.startswith("couldn't connect: "), out.stdout)


if __name__ == "__main__":
    unittest.main()
