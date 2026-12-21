#!/usr/bin/env python3
"""churn's check that a server keeps a session's connection open.

A reconnect places a session on a thread afresh: a free rebalance, which on
the benchmark's loopback costs a connect, not the round trips and TLS
handshake it costs on a real network. So the churn profile asks a server not
to close a connection a session is using: an idle timeout of 30 s or more,
and no Connection: close or request limit closing it sooner.

Sends REQUESTS baseline GETs one after another on one connection (200, as many
as churn's longest session), each to be answered 200 without Connection:
close, then sends nothing: the server must neither close the connection nor
send anything before IDLE seconds have passed since the last request went
out. Counted from the send, not the answer, so a timer that runs IDLE seconds
from the request's arrival passes.

Usage: python3 validate-keepalive.py [host] [port] [requests] [idle_s]
  Defaults: localhost 8080 200 30
  Exit code 0 = passed, 1 = failed, with the reason on stdout
"""

import socket
import sys
import time

HOST = sys.argv[1] if len(sys.argv) > 1 else "localhost"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8080
REQUESTS = int(sys.argv[3]) if len(sys.argv) > 3 else 200
IDLE = float(sys.argv[4]) if len(sys.argv) > 4 else 30.0

REQUEST = b"GET /baseline11?a=13&b=42 HTTP/1.1\r\nHost: localhost\r\n\r\n"
ANSWER_TIMEOUT = 10


class Closed(Exception):
    """The server closed the connection, with a FIN or a reset."""


class Reader:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def fill(self):
        try:
            data = self.sock.recv(65536)
        except ConnectionResetError:
            raise Closed() from None
        if not data:
            raise Closed()
        self.buf += data

    def line(self):
        while b"\r\n" not in self.buf:
            self.fill()
        line, self.buf = self.buf.split(b"\r\n", 1)
        return line

    def take(self, n):
        while len(self.buf) < n:
            self.fill()
        self.buf = self.buf[n:]


def read_response(r):
    """One response's status, its Connection header, and whether its length
    was given; the body is read past."""
    parts = r.line().split(b" ", 2)
    status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    headers = {}
    while True:
        line = r.line()
        if not line:
            break
        name, _, value = line.partition(b":")
        name = name.strip().lower().decode("latin-1")
        headers[name] = (headers.get(name, "") + "," + value.strip().decode("latin-1")).lower()
    if "chunked" in headers.get("transfer-encoding", ""):
        while True:
            size = int(r.line().split(b";")[0], 16)
            if size == 0:
                while r.line():  # trailers, up to the empty line
                    pass
                break
            r.take(size + 2)
        sized = True
    elif "content-length" in headers:
        r.take(int(headers["content-length"].strip(",").split(",")[0]))
        sized = True
    else:
        sized = False
    return status, headers.get("connection", ""), sized


def fail(msg):
    print(msg)
    return 1


def main():
    try:
        sock = socket.create_connection((HOST, PORT), timeout=ANSWER_TIMEOUT)
    except OSError as e:
        return fail("couldn't connect: %s" % e)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    r = Reader(sock)

    sent = 0.0
    for i in range(1, REQUESTS + 1):
        sent = time.monotonic()
        try:
            sock.sendall(REQUEST)
            status, connection, sized = read_response(r)
        except Closed:
            return fail("the server closed the connection at request %d of %d" % (i, REQUESTS))
        except socket.timeout:
            return fail("request %d of %d: no answer in %ds" % (i, REQUESTS, ANSWER_TIMEOUT))
        except (OSError, ValueError) as e:
            return fail("request %d of %d: %s" % (i, REQUESTS, e))
        if status != 200:
            return fail("request %d of %d: HTTP %d" % (i, REQUESTS, status))
        if "close" in connection:
            return fail("request %d of %d was answered with Connection: close" % (i, REQUESTS))
        if not sized:
            return fail("request %d of %d was answered with neither Content-Length nor chunked, "
                        "so its body ends with the connection" % (i, REQUESTS))

    answered = time.monotonic()
    if r.buf:
        return fail("the server sent %d bytes more than the %d answers" % (len(r.buf), REQUESTS))
    deadline = sent + IDLE
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        sock.settimeout(left)
        try:
            data = sock.recv(4096)
        except socket.timeout:
            break
        except ConnectionResetError:
            data = b""
        if time.monotonic() >= deadline:
            break  # at the deadline or after it: the server kept it long enough
        idle = time.monotonic() - answered
        if not data:
            return fail("the server closed the connection after %.1fs idle, under the %gs it has to keep it"
                        % (idle, IDLE))
        first = data.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        return fail("the server sent '%s' unasked after %.1fs idle, under the %gs it has to keep "
                    "the connection" % (first, idle, IDLE))
    sock.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
