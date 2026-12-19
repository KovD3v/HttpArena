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
  - open files: gcannon reserves a socket for each of its -c slots as it
    starts, which can be past the hard limit the runner was started with;
    raised with `sudo -n prlimit`, as conn_hold.py does.
  - the server's CPU and memory over exactly each window: its cgroup's
    usage_usec at gcannon's marks ("gcannon: step N window open, R sessions/s"
    and "gcannon: step N window closed"; a step measured again marks a pair of
    its own), and its memory as each window closes (memory.current less
    inactive_file, as docker stats reports it).
  - its busiest thread: at the same marks, the time on CPU of every thread in
    its cgroup (/proc/<tid>/schedstat), and busiest_pct, the most any one of
    them ran, as a share of the window. A server that keeps each connection on
    the thread that accepted it runs some threads flat out while others have
    time to spare. Per thread, not per CPU: a thread that isn't pinned moves
    between CPUs, and a per-CPU reading would average its load away.

stdout is one JSON object, on one line: a record of every window and what the
row is ranked on. stderr is gcannon's, passed through, with a line for each
window and a table of them at the end. Usage:

    churn.py --conns N --port P [--probe 127.0.0.2,127.0.0.32] [--cpu-stat FILE]
             -- <gcannon command prefix...> --args-- <gcannon arguments...>
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
import threading
import time

import conn_hold  # gcannon's version, the listener probe, the open-file limit, the cgroup's CPU and memory

# Session mode (--session-rate), its window marks, and the sessions block in --json.
MIN_VERSION = (0, 17, 0)
# "gcannon: step N window open|closed", anchored: gcannon's timeline lines,
# "gcannon: 25.0s, step 3: ...", are not marks
MARK = conn_hold.STEP_EDGE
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


def threads_cpu(cg_dir: str | None, proc: str = "/proc") -> dict[int, int] | None:
    """Every thread of the cgroup and its time on CPU now; None without a cgroup."""
    if not cg_dir:
        return None
    out = {}
    for tid in cgroup_threads(cg_dir):
        ns = thread_cpu_ns(tid, proc)
        if ns is not None:
            out[tid] = ns
    return out


def busiest_pct(at_open: dict | None, at_close: dict | None, sec: float) -> float | None:
    """The most CPU time any one thread gained over the window, as a percentage
    of the window: 100 is a thread that ran all of it. A thread born inside the
    window counts from 0; one whose number went to a new thread is left out."""
    if at_open is None or not at_close or sec <= 0:
        return None
    gains = [ns - at_open.get(tid, 0) for tid, ns in at_close.items() if ns >= at_open.get(tid, 0)]
    return 100.0 * max(gains) / (sec * 1e9) if gains else None


# ── Windows ──────────────────────────────────────────────────────────────────

def _r(v, d=1):
    return round(v, d) if v is not None else None


def _window_cpu(w: dict) -> tuple[float | None, float]:
    """The server's CPU over a window, in percent of a CPU, and the window's length."""
    o, c = w.get("cpu_open"), w.get("cpu_close")
    sec = (w.get("t_close") or 0) - (w.get("t_open") or 0)
    if o is None or c is None or c < o or sec <= 0:
        return None, sec
    return 100.0 * (c - o) / (sec * 1e6), sec


def match(steps: list[dict], windows: list[dict]) -> list[tuple[dict, dict]]:
    """gcannon's windows paired with the server's: a step's n-th entry in
    sessions.steps is the n-th window marked with its number. A window whose
    marks were not seen gets no figures of the server's rather than another's."""
    marked = collections.defaultdict(list)
    for w in windows:
        marked[w["step"]].append(w)
    used: collections.Counter = collections.Counter()
    out = []
    for s in steps:
        ws, n = marked.get(s.get("step")) or [], used[s.get("step")]
        out.append((s, ws[n] if n < len(ws) else {}))
        used[s.get("step")] += 1
    return out


def record(s: dict, w: dict) -> dict:
    """One window as the row keeps it: gcannon's figures (a sessions.steps entry)
    and the server's (w, from the marks). rps counts the 2xx answers alone, as
    every adapter's does (MIN_2XX_SHARE, scripts/lib/common.sh)."""
    sec = s.get("elapsed_sec") or 0
    return {
        "step": s.get("step"),
        "rate": s.get("rate"),
        "pass": bool(s.get("pass")),
        "fail": s.get("fail"),
        "rps": round(((s.get("status") or {}).get("2xx") or 0) / sec) if sec else 0,
        # the requests' p99, template by template: the GET first, then each /spin
        "tpl_p99_us": [(t.get("latency_us") or {}).get("p99") for t in s.get("per_template") or []],
        "connect_p99_us": (s.get("connect_us") or {}).get("p99"),
        "reconnects": s.get("reconnects") or 0,
        "cpu_pct": _r(_window_cpu(w)[0]),
        "busiest_pct": _r(w.get("busiest_pct")),
    }


def _us(v) -> str:
    return "%.1fus" % v if v is not None else "n/a"


def _num(v, fmt: str) -> str:
    return fmt % v if v is not None else "n/a"


def summarize(sess: dict, pairs: list[tuple[dict, dict]], recs: list[dict]) -> dict:
    """What the row is ranked on and reports. The plan is sessions.rates, every
    step of it. Steps held: those with a window that passed (one measured again
    counts once). The hold: the steps whose rate the plan repeats (80%, three
    times); the GET's p99 there is the worst of its windows that passed, None when
    none did. The rest is the last window that passed: its rps, latencies, CPU
    and memory; the status classes and reconnects are those of every window that
    passed."""
    rates = [int(r) for r in sess.get("rates") or []]
    hold = {i + 1 for i, r in enumerate(rates) if rates.count(r) > 1}
    passed = [i for i, r in enumerate(recs) if r["pass"]]
    held = len({recs[i]["step"] for i in passed})
    at_hold = [recs[i] for i in passed if recs[i]["step"] in hold]
    get_p99 = max((r["tpl_p99_us"][0] for r in at_hold if r["tpl_p99_us"] and r["tpl_p99_us"][0] is not None),
                  default=None)
    busiest = max((r["busiest_pct"] for r in at_hold if r["busiest_pct"] is not None), default=None)
    status: dict[str, int] = {}
    for i in passed:
        for k, v in (pairs[i][0].get("status") or {}).items():
            status[k] = status.get(k, 0) + int(v or 0)
    last = None
    if passed:
        s, w = pairs[passed[-1]]
        lat, mem = s.get("latency_us") or {}, w.get("mem_kib")
        last = {"step": s.get("step"), "rps": recs[passed[-1]]["rps"], "p50_us": lat.get("p50"),
                "p99_us": lat.get("p99"), "p999_us": lat.get("p999"), "cpu_pct": recs[passed[-1]]["cpu_pct"],
                "mem_mib": _r(mem / 1024.0) if mem is not None else None}
    out = {
        "steps_held": held,
        "steps_total": len(rates),
        "stopped": sess.get("stopped") or "unknown",
        "get_p99_us": get_p99,
        "last": last,
        "status": status,
        "reconnects": sum(recs[i]["reconnects"] for i in passed),
        "window_sec": sess.get("window_sec"),
    }
    out["line"] = "held %d/%d steps (stopped: %s) | hold: %s | %s | reconnects %d" % (
        held, len(rates), out["stopped"],
        "GET p99 %s, busiest thread %s" % (_us(get_p99), _num(busiest, "%.1f%%")) if at_hold else "not reached",
        "last held, step %s: %d req/s, p99 %s, CPU %s" % (last["step"], last["rps"], _us(last["p99_us"]),
                                                         _num(last["cpu_pct"], "%.1f%%")) if last
        else "last held: none", out["reconnects"])
    return out


def _lat(us) -> str:
    if us is None:
        return "n/a"
    return "%dus" % us if us < 1000 else "%.1fms" % (us / 1e3) if us < 1e6 else "%.2fs" % (us / 1e6)


def _table(recs: list[dict]) -> None:
    log("step  sessions/s    req/s  GET p99  CPU     busiest  held")
    prev = None
    for r in recs:
        log("%4s%s %10s  %7s  %-7s  %-6s  %-7s  %s" % (
            r["step"], "r" if r["step"] == prev else " ", r["rate"], r["rps"],
            _lat(r["tpl_p99_us"][0] if r["tpl_p99_us"] else None), _num(r["cpu_pct"], "%.0f%%"),
            _num(r["busiest_pct"], "%.0f%%"), "yes" if r["pass"] else "no (%s)" % (r["fail"] or "?")))
        prev = r["step"]


# ── The run ──────────────────────────────────────────────────────────────────

def _error(msg: str) -> dict:
    log(msg)
    return {"churn_error": msg}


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

    # gcannon takes a socket for every slot as it starts: -c plus its own
    if not any(os.path.basename(p) == "docker" for p in prefix):
        err = conn_hold._raise_nofile(args.conns + 4096)
        if err:
            return _error(err)

    cg_dir = os.path.dirname(args.cpu_stat) if args.cpu_stat else None
    windows: list[dict] = []
    proc = subprocess.Popen(prefix + gargs, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, text=True, errors="replace")

    def watch() -> None:
        # The cgroup's counters and the threads are read as soon as a mark is
        # seen, before the line is passed on.
        cur: dict | None = None
        assert proc.stderr is not None
        for line in proc.stderr:
            m = MARK.match(line)
            if m and m.group(2) == "open":
                cur = {"step": int(m.group(1)), "cpu_open": conn_hold._cpu_usec(args.cpu_stat),
                       "t_open": time.monotonic(), "threads_open": threads_cpu(cg_dir)}
                windows.append(cur)
            elif m and cur is not None and cur["step"] == int(m.group(1)):
                cur.update(cpu_close=conn_hold._cpu_usec(args.cpu_stat), t_close=time.monotonic(),
                           mem_kib=conn_hold._cgroup_usage_kib(args.cpu_stat))
                cur["busiest_pct"] = busiest_pct(cur.pop("threads_open"), threads_cpu(cg_dir),
                                                 cur["t_close"] - cur["t_open"])
                pct, _sec = _window_cpu(cur)
                sys.stderr.write(line)
                log("step %d window: server CPU %s, memory %s MiB, busiest thread %s" % (
                    cur["step"], _num(pct, "%.0f%%"),
                    _num(cur["mem_kib"] / 1024.0 if cur["mem_kib"] is not None else None, "%.0f"),
                    _num(cur["busiest_pct"], "%.0f%%")))
                cur = None
                continue
            sys.stderr.write(line)
        sys.stderr.flush()

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    # Not communicate(): it reads stderr too, and would race the thread for the
    # marks (conn_hold.py lost one that way).
    assert proc.stdout is not None
    out = proc.stdout.read()
    proc.wait()
    t.join(timeout=30)

    # gcannon prints its report even when no step passed (exit 1): that run is a
    # result, with nothing held. Killed (SIGTERM, the adapter's timeout), it
    # prints none, and the run is not one.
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
        return _error("gcannon was stopped before the plan ended, so the run is not a result")
    steps = sess["steps"]
    if steps and not windows:
        return _error("gcannon measured %d windows but none of their marks was seen on its stderr"
                      % len(steps))

    pairs = match(steps, windows)
    recs = [record(s, w) for s, w in pairs]
    # A run that ends on a window that passed, short of the plan, was cut off:
    # gcannon stops early only on a step that fails.
    measured = len({r["step"] for r in recs})
    if recs and recs[-1]["pass"] and measured < len(sess.get("rates") or []):
        return _error("the run ended after %d of %d steps with its last window passing: cut off, "
                      "not a result" % (measured, len(sess.get("rates") or [])))
    _table(recs)
    out = summarize(sess, pairs, recs)
    log(out["line"])
    out["steps"] = recs
    return out


def main(argv: list[str]) -> int:
    if "--" not in argv or "--args--" not in argv:
        print(__doc__, file=sys.stderr)
        return 2
    i, j = argv.index("--"), argv.index("--args--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--conns", type=int, required=True, help="gcannon's -c: the most sessions open at once")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--probe", default="", help="addresses that must have a listener on --port")
    ap.add_argument("--cpu-stat", dest="cpu_stat", help="the server cgroup's cpu.stat")
    args = ap.parse_args(argv[:i])
    # one line: the log has the table and the summary line for reading
    print(json.dumps(run(args, argv[i + 1:j], argv[j + 1:]), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
