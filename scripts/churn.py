#!/usr/bin/env python3
"""Run gcannon's session mode for the churn profile, and read the server's side
of every window.

churn: sessions arrive at a rate that rises a step at a time, each for its own
number of requests, each with one request for life, some of them costly
(gcannon >= 0.17.0, --session-rate). gcannon measures a window at every step
and stops at the first step that fails. What this wrapper adds is what the
client can't see:

  - a listener on every address the sessions are spread over (--addr-span 32:
    127.0.0.1 to .32), probed first, so that a server bound to 127.0.0.1 alone
    is reported as such rather than as a run of failed connects.
  - open files: up to -c sessions at once, a socket each, which can be past the
    hard limit the runner was started with; raised with `sudo -n prlimit`, as
    conn_hold.py does.
  - the server's CPU and memory over exactly each window: its cgroup's
    usage_usec at gcannon's marks ("gcannon: step N window open, R sessions/s"
    and "gcannon: step N window closed"; a step measured again marks a pair of
    its own), and its memory as each window closes (memory.current less
    inactive_file, as docker stats reports it).
  - how the server spreads its work over its threads. Every second inside a
    window, the time on CPU of every thread in its cgroup (/proc/<tid>/schedstat).
    Among its K busiest threads, K being the server's CPUs: busiest_pct, the
    busiest one's average busy share over the window, and hot_share, the share
    of their one-second samples at 95% busy or more. A server that keeps each
    connection on the thread that accepted it runs some threads flat out while
    others have time to spare; one that hands work to whichever thread is free
    keeps them level. Per thread, not per CPU: a thread that isn't pinned moves
    between CPUs, and a per-CPU reading would average its load away.

stdout is one JSON object, on one line: a record of every window, gcannon's
figures and the server's side by side, what the row is ranked on, and gcannon's
own report ("gcannon", less its timeline). stderr is gcannon's, passed through,
with a line for each window and a table of them at the end. Usage:

    churn.py --conns N --port P --server-cpus K [--probe 127.0.0.2,127.0.0.32]
             [--cpu-stat FILE] [--interval 1]
             -- <gcannon command prefix...> --args-- <gcannon arguments...>
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time

import conn_hold  # gcannon's version, the listener probe, the open-file limit, the cgroup's CPU and memory

# Session mode (--session-rate), its window marks, and the sessions block in --json.
MIN_VERSION = (0, 17, 0)
# A one-second sample at this share of a CPU or more is a hot one.
HOT = 0.95
MARK = re.compile(r"^gcannon: step (\d+) window (open|closed)")
CLK_TCK = os.sysconf("SC_CLK_TCK")


def log(msg: str) -> None:
    print(f"[churn] {msg}", file=sys.stderr, flush=True)


# ── The server's threads ─────────────────────────────────────────────────────

def cgroup_threads(cg_dir: str) -> set[int]:
    """The threads in the server's cgroup and in any below it (a container that
    makes cgroups of its own), numbered as the host numbers them."""
    tids: set[int] = set()
    for root, _dirs, _files in os.walk(cg_dir):
        try:
            with open(os.path.join(root, "cgroup.threads")) as f:
                tids.update(int(t) for t in f.read().split())
        except (OSError, ValueError):
            pass
    return tids


def thread_cpu_ns(tid: int, proc: str = "/proc") -> int | None:
    """Nanoseconds the thread has spent on a CPU: the first field of
    /proc/<tid>/schedstat, or utime + stime from /proc/<tid>/stat where that one
    is missing or reads 0 (a kernel without schedstats). None once it is gone."""
    try:
        with open(f"{proc}/{tid}/schedstat") as f:
            ns = int(f.read().split()[0])
        if ns > 0:
            return ns
    except (OSError, ValueError, IndexError):
        pass
    try:
        with open(f"{proc}/{tid}/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) * 1_000_000_000 // CLK_TCK
    except (OSError, ValueError, IndexError):
        return None


class ThreadSampler:
    """The time on CPU of every thread in the server's cgroup, read every
    `interval` seconds from start() to stop(). Per thread: its CPU time and the
    wall time it was read over (busy, seen, in ns), and the busy share of each
    sample, a whole interval's CPU time over its wall time (shares). The piece
    read when the window closes, less than half an interval, adds to the
    totals only."""

    def __init__(self, cg_dir: str, interval: float = 1.0, proc: str = "/proc"):
        self.cg_dir, self.interval, self.proc = cg_dir, interval, proc
        self.busy: dict[int, int] = collections.defaultdict(int)
        self.seen: dict[int, int] = collections.defaultdict(int)
        self.shares: dict[int, list[float]] = collections.defaultdict(list)
        self._last: dict[int, tuple[int, int]] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _read(self) -> None:
        for tid in cgroup_threads(self.cg_dir):
            now = time.monotonic_ns()
            ns = thread_cpu_ns(tid, self.proc)
            if ns is None:
                continue
            prev = self._last.get(tid)
            self._last[tid] = (now, ns)
            if prev is None:
                continue
            wall, cpu = now - prev[0], ns - prev[1]
            if wall <= 0 or cpu < 0:   # a thread's number taken by a new one
                continue
            self.busy[tid] += cpu
            self.seen[tid] += wall
            if wall >= self.interval * 0.5e9:
                self.shares[tid].append(cpu / wall)

    def _run(self) -> None:
        start = time.monotonic()
        self._read()
        k = 1
        while not self._stop.wait(max(0.0, start + k * self.interval - time.monotonic())):
            self._read()
            k += 1

    def start(self) -> "ThreadSampler":
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> "ThreadSampler":
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self._read()
        return self


def thread_figures(busy: dict, seen: dict, shares: dict, k: int, hot: float = HOT):
    """(busiest_pct, hot_share) over the k threads with the most CPU time in the
    window: the busiest one's CPU time over the wall time it was read for, in
    percent of a CPU, and the share of the k threads' samples at `hot` or more.
    (None, None) when no thread was read."""
    top = sorted(busy, key=lambda t: busy[t], reverse=True)[:max(k, 1)]
    if not top or not seen.get(top[0]):
        return None, None
    busiest = 100.0 * busy[top[0]] / seen[top[0]]
    samples = [s for t in top for s in shares.get(t, ())]
    hot_share = sum(1 for s in samples if s >= hot) / len(samples) if samples else None
    return busiest, hot_share


# ── The plan ─────────────────────────────────────────────────────────────────

def _flag(gargs: list[str], name: str) -> str | None:
    try:
        return gargs[gargs.index(name) + 1]
    except (ValueError, IndexError):
        return None


def plan_rates(gargs: list[str]) -> list[int]:
    """--session-rate: new sessions a second, one value a step."""
    return [int(v) for v in (_flag(gargs, "--session-rate") or "").split(",") if v.strip()]


def mean_requests(spec: str) -> float:
    """The mean requests per session of a --session-requests weighting
    ("1-9:20,25:15"): each item's middle, by weight."""
    total = weights = 0.0
    for item in spec.split(","):
        span, w = item.rsplit(":", 1)
        lo, _, hi = span.partition("-")
        total += float(w) * (int(lo) + int(hi or lo)) / 2.0
        weights += float(w)
    return total / weights


SPIN = re.compile(rb"^[A-Z]+ /spin/(?:\{RAND:(\d+):(\d+)\}|(\d+))[ ?/]")


def template_spin_us(path: str) -> float:
    """The mean spin a --raw template asks for: the middle of /spin/{RAND:lo:hi},
    a fixed /spin/<us>, or 0 for any other request."""
    with open(path, "rb") as f:
        m = SPIN.match(f.readline())
    if not m:
        return 0.0
    return float(m.group(3)) if m.group(3) else (int(m.group(1)) + int(m.group(2))) / 2.0


def plan_cost_us(gargs: list[str]) -> float | None:
    """The /spin CPU a session asks for on average, in microseconds: its mean
    requests (--session-requests) times the mean spin of its request, drawn by
    --session-mix weight from the --raw templates. None when the plan can't be
    read."""
    try:
        paths = (_flag(gargs, "--raw") or "").split(",")
        spins = [template_spin_us(p) for p in paths if p]
        mix = [float(w) for w in (_flag(gargs, "--session-mix") or "").split(",") if w.strip()] \
            or [1.0] * len(spins)
        if not spins or len(mix) != len(spins):
            return None
        return mean_requests(_flag(gargs, "--session-requests") or "") \
            * sum(w * s for w, s in zip(mix, spins)) / sum(mix)
    except (OSError, ValueError, ZeroDivisionError):
        return None


def hold_steps(rates: list[int]) -> set[int]:
    """The steps of the hold, numbered from 1: those at the rate the plan repeats
    most (the 80% one, three times), or, in a plan that repeats none, at its
    highest rate."""
    if not rates:
        return set()
    counts = collections.Counter(rates)
    most = max(counts.values())
    rate = max(r for r, c in counts.items() if c == most) if most > 1 else max(rates)
    return {i + 1 for i, r in enumerate(rates) if r == rate}


# ── Windows ──────────────────────────────────────────────────────────────────

def _window_cpu(w: dict) -> tuple[int | None, float | None]:
    o, c = w.get("cpu_open"), w.get("cpu_close")
    sec = (w.get("t_close") or 0) - (w.get("t_open") or 0)
    if o is None or c is None or c < o or sec <= 0:
        return None, None
    return c - o, 100.0 * (c - o) / (sec * 1e6)


def _r(v, d=1):
    return round(v, d) if v is not None else None


def load_pct(rate, cost_us: float | None, cpus: int) -> float | None:
    """The CPU a rate of sessions asks for, in percent of the server's CPUs."""
    return _r(100.0 * rate * cost_us / (cpus * 1e6)) if rate and cost_us and cpus else None


def record(s: dict, w: dict, cost_us: float | None, cpus: int) -> dict:
    """One window: gcannon's figures for it (a sessions.steps entry) and the
    server's (w, from the marks)."""
    rate = s.get("rate")
    lat = s.get("latency_us") or {}
    tpl = [(t.get("latency_us") or {}).get("p99") for t in s.get("per_template") or []]
    _usec, cpu_pct = _window_cpu(w)
    mem = w.get("mem_kib")
    # gcannon's rps counts every answer; this one the 2xx alone, as every
    # adapter's does (MIN_2XX_SHARE, scripts/lib/common.sh)
    answered, ok = s.get("responses"), (s.get("status") or {}).get("2xx")
    rps = (s.get("rps") or 0) * (ok / answered if answered and ok is not None else 1)
    return {
        "step": s.get("step"),
        "retry": bool(s.get("retry")),
        "rate": rate,
        "load_pct": load_pct(rate, cost_us, cpus),
        "open": s.get("open"),
        "rps": round(rps),
        "p50_us": lat.get("p50"),
        "p99_us": lat.get("p99"),
        "p999_us": lat.get("p999"),
        "get_p99_us": tpl[0] if tpl else None,
        "p99_us_by_template": tpl,
        "connect_p99_us": (s.get("connect_us") or {}).get("p99"),
        "reconnects": s.get("reconnects") or 0,
        "dropped": s.get("dropped") or 0,
        "errors": sum(int(v or 0) for v in (s.get("errors") or {}).values()),
        "pass": bool(s.get("pass")),
        "fail": s.get("fail"),
        "cpu_pct": _r(cpu_pct),
        "mem_mib": _r(mem / 1024.0) if mem is not None else None,
        "busiest_pct": _r(w.get("busiest_pct")),
        "hot_share": _r(w.get("hot_share"), 3),
    }


def records(steps: list[dict], windows: list[dict], cost_us: float | None, cpus: int) -> list[dict]:
    """gcannon's windows matched to the marks, step by step: a step's n-th entry
    in sessions.steps is the n-th window marked with its number."""
    marked = collections.defaultdict(list)
    for w in windows:
        marked[w["step"]].append(w)
    used: collections.Counter = collections.Counter()
    out = []
    for s in steps:
        ws = marked.get(s.get("step")) or []
        w = ws[min(used[s.get("step")], len(ws) - 1)] if ws else {}
        used[s.get("step")] += 1
        out.append(record(s, w, cost_us, cpus))
    return out


def _us(v) -> str:
    return "%.1fus" % v if v is not None else "n/a"


def _num(v, fmt: str) -> str:
    return fmt % v if v is not None else "n/a"


def summarize(g: dict, recs: list[dict], rates: list[int], cost_us: float | None, cpus: int) -> dict:
    """What the row is ranked on and reports. Steps held: those with a window
    that passed (one measured again counts once). The GET's p99 at the hold: the
    worst of the windows that passed at the hold's rate, None when no step of
    the hold passed. The rest is the last window that passed: its rate, rps,
    latencies, CPU and memory; the status classes and reconnects are those of
    every window that passed."""
    sess = g.get("sessions") or {}
    passed = [r for r in recs if r["pass"]]
    held = len({r["step"] for r in passed})
    hsteps = hold_steps(rates)
    hold = [r for r in passed if r["step"] in hsteps]
    worst = lambda k: max((r[k] for r in hold if r.get(k) is not None), default=None)  # noqa: E731
    last = passed[-1] if passed else None
    hold_rate = rates[min(hsteps) - 1] if hsteps else None
    hold_load = load_pct(hold_rate, cost_us, cpus)
    status: dict[str, int] = {}
    for s in [s for s, r in zip(sess.get("steps") or [], recs) if r["pass"]]:
        for k, v in (s.get("status") or {}).items():
            status[k] = status.get(k, 0) + int(v or 0)
    out = {
        "steps_held": held,
        "steps_total": len(rates),
        "stopped": sess.get("stopped") or "unknown",
        "get_p99_us": worst("get_p99_us"),
        "max_rate": last["rate"] if last else 0,
        "hold": {"rate": hold_rate, "load_pct": hold_load, "get_p99_us": worst("get_p99_us"),
                 "hot_share": worst("hot_share"), "busiest_pct": worst("busiest_pct")},
        "last": last,
        "status": status,
        "reconnects": sum(r["reconnects"] for r in passed),
        "window_sec": sess.get("window_sec"),
        "server_cpus": cpus,
    }
    h = out["hold"]
    hold_txt = (("GET p99 %s, hot %s, busiest thread %s" % (_us(h["get_p99_us"]), _num(h["hot_share"], "%.2f"),
                                                          _num(h["busiest_pct"], "%.1f%%")))
                if hold else "not reached")
    top_txt = (("top held %s/s, %s: %d req/s, p99 %s, CPU %s" % (
                    last["rate"], _num(last["load_pct"], "%.0f%%"), last["rps"], _us(last["p99_us"]),
                    _num(last["cpu_pct"], "%.1f%%")))
               if last else "top held none")
    out["line"] = "held %d/%d steps (stopped: %s) | hold %s/s, %s of %d CPUs: %s | %s | reconnects %d" % (
        held, len(rates), out["stopped"], hold_rate if hold_rate is not None else "?",
        _num(hold_load, "%.0f%%"), cpus, hold_txt, top_txt, out["reconnects"])
    return out


def _lat(us) -> str:
    if us is None:
        return "n/a"
    return "%dus" % us if us < 1000 else "%.1fms" % (us / 1e3) if us < 1e6 else "%.2fs" % (us / 1e6)


def _table(recs: list[dict]) -> None:
    log("step  rate/s  load     open    req/s  p99      GET p99  CPU     mem MiB  busiest  hot   held")
    for r in recs:
        log("%4s%s %7s  %4s  %7s  %7s  %-7s  %-7s  %-6s  %-7s  %-7s  %-4s  %s" % (
            r["step"], "r" if r["retry"] else " ", r["rate"], _num(r["load_pct"], "%.0f%%"),
            r["open"] if r["open"] is not None else "n/a", r["rps"], _lat(r["p99_us"]), _lat(r["get_p99_us"]),
            _num(r["cpu_pct"], "%.0f%%"), _num(r["mem_mib"], "%.0f"), _num(r["busiest_pct"], "%.0f%%"),
            _num(r["hot_share"], "%.2f"), "yes" if r["pass"] else "no (%s)" % (r["fail"] or "?")))


# ── The run ──────────────────────────────────────────────────────────────────

def _error(msg: str) -> dict:
    log(msg)
    return {"churn_error": msg}


def _threads(w: dict, args) -> None:
    """A window's thread figures, once it has closed, and a line for the log."""
    sampler = w.pop("sampler", None)
    if sampler is not None:
        sampler.stop()
        w["busiest_pct"], w["hot_share"] = thread_figures(sampler.busy, sampler.seen, sampler.shares,
                                                          args.server_cpus)
        w["threads"] = len(sampler.busy)
    _usec, pct = _window_cpu(w)
    log("step %d window: server CPU %s, memory %s MiB, %s threads, busiest %s, hot %s" % (
        w["step"], _num(pct, "%.0f%%"),
        _num(w["mem_kib"] / 1024.0 if w.get("mem_kib") is not None else None, "%.0f"),
        w.get("threads", "n/a"), _num(w.get("busiest_pct"), "%.0f%%"), _num(w.get("hot_share"), "%.2f")))


def run(args, prefix: list[str], gargs: list[str]) -> dict:
    ver = conn_hold._version(prefix)
    if ver is None or ver < MIN_VERSION:
        # prefix[-1] is the binary or the image: which gcannon was asked
        return _error("churn needs gcannon >= %s (session mode: --session-rate); %s %s" % (
            ".".join(map(str, MIN_VERSION)), prefix[-1],
            "is " + ".".join(map(str, ver)) if ver else
            "did not answer --version (an older gcannon, or an image that did not build)"))

    for addr in [a for a in args.probe.split(",") if a]:
        err = conn_hold._probe(addr, args.port)
        if err:
            return _error(f"no listener reachable on {addr}:{args.port} ({err}): churn spreads its "
                          "sessions over 127.0.0.1-127.0.0.32, so the server must listen on 0.0.0.0 "
                          "or [::], not 127.0.0.1 or localhost alone")

    if not any(os.path.basename(p) == "docker" for p in prefix):
        err = conn_hold._raise_nofile(args.conns + 4096)
        if err:
            return _error(err)

    cg_dir = os.path.dirname(args.cpu_stat) if args.cpu_stat else None
    windows: list[dict] = []
    proc = subprocess.Popen(prefix + gargs, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True)
    # Stopped from outside (the adapter's timeout), gcannon is stopped too, and
    # reports what it measured rather than running on with nobody reading it.
    signal.signal(signal.SIGTERM, lambda *_: proc.send_signal(signal.SIGINT))

    def watch() -> None:
        # The cgroup's counters are read as soon as a mark is seen, before the
        # line is passed on; the threads are started and stopped after.
        cur: dict | None = None
        assert proc.stderr is not None
        for line in proc.stderr:
            m = MARK.match(line)
            if m and m.group(2) == "open":
                if cur is not None and cur.get("sampler") is not None:
                    cur.pop("sampler").stop()   # a window that never closed has no figures
                cur = {"step": int(m.group(1)), "cpu_open": conn_hold._cpu_usec(args.cpu_stat),
                       "t_open": time.monotonic()}
                windows.append(cur)
                sys.stderr.write(line)
                if cg_dir:
                    cur["sampler"] = ThreadSampler(cg_dir, args.interval, args.proc).start()
            elif m and cur is not None and cur["step"] == int(m.group(1)):
                cur.update(cpu_close=conn_hold._cpu_usec(args.cpu_stat), t_close=time.monotonic(),
                           mem_kib=conn_hold._cgroup_usage_kib(args.cpu_stat))
                sys.stderr.write(line)
                _threads(cur, args)
                cur = None
            else:
                sys.stderr.write(line)
        sys.stderr.flush()
        if cur is not None and cur.get("sampler") is not None:
            cur.pop("sampler").stop()   # gcannon ended inside a window: it has no figures

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    # Not communicate(): it reads stderr too, and would race the thread for the
    # marks (conn_hold.py lost one that way).
    assert proc.stdout is not None
    out = proc.stdout.read()
    proc.wait()
    t.join(timeout=30)

    start, end = out.find("{"), out.rfind("}")
    try:
        g = json.loads(out[start:end + 1])
    except ValueError:
        return _error(f"gcannon exited {proc.returncode} without a JSON report: "
                      f"{out.strip()[:300] or '<no output>'}")
    sess = g.get("sessions")
    if not isinstance(sess, dict) or not isinstance(sess.get("steps"), list):
        return _error("gcannon's report has no sessions block (churn needs gcannon >= %s)"
                      % ".".join(map(str, MIN_VERSION)))
    if sess.get("stopped") == "interrupted":
        return _error("gcannon was stopped before the plan ended (the adapter's timeout?), "
                      "so the run is not a result")

    rates = [int(r) for r in sess.get("rates") or []] or plan_rates(gargs)
    cost_us = plan_cost_us(gargs)
    recs = records(sess["steps"], windows, cost_us, args.server_cpus)
    _table(recs)
    out = summarize(g, recs, rates, cost_us, args.server_cpus)
    log(out["line"])
    out["steps"] = recs
    # gcannon's report as it came, for a look later, less its timeline (a line
    # every few seconds of the whole run), which nothing here reads
    out["gcannon"] = dict(g, sessions={k: v for k, v in sess.items() if k != "timeline"})
    return out


def main(argv: list[str]) -> int:
    if "--" not in argv or "--args--" not in argv:
        print(__doc__, file=sys.stderr)
        return 2
    i, j = argv.index("--"), argv.index("--args--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--conns", type=int, required=True, help="gcannon's -c: the most sessions open at once")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--server-cpus", dest="server_cpus", type=int, required=True,
                    help="the server's CPUs: how many of its busiest threads are read, and the load's basis")
    ap.add_argument("--probe", default="", help="addresses that must have a listener on --port")
    ap.add_argument("--cpu-stat", dest="cpu_stat", help="the server cgroup's cpu.stat")
    ap.add_argument("--interval", type=float, default=1.0, help="seconds between thread readings")
    ap.add_argument("--proc", default="/proc", help=argparse.SUPPRESS)
    args = ap.parse_args(argv[:i])
    # one line: the log has the table and the summary line for reading
    print(json.dumps(run(args, argv[i + 1:j], argv[j + 1:]), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
