---
title: Implementation Guidelines
seo_title: "Connection Churn Benchmark: Implementation Guide"
description: "What the churn profile asks of an entry - the /spin endpoint, a listener on every loopback address and connections kept open - how its sessions are sent, what is read on the server, and how it ranks."
---
{{< type-rules standard="Bind `/spin/{us}` with the framework's own router and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. `us` may have leading zeros, and is read in decimal. Listen on 0.0.0.0 or [::]. Keep a session's connection open: an idle timeout of 30 s or more, and no `Connection: close` or request limit closing it sooner." tuned="Bind `/spin/{us}` with the framework's own router and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. `us` may have leading zeros, and is read in decimal. Listen on 0.0.0.0 or [::]. Keep a session's connection open: an idle timeout of 30 s or more, and no `Connection: close` or request limit closing it sooner. How the server spreads connections over its threads, and when it moves them, may be tuned: that is what the profile measures. The spin itself may not, and neither may the thread /spin runs on." engine="Bind `/spin/{us}` and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. `us` may have leading zeros, and is read in decimal. Listen on 0.0.0.0 or [::]. Keep a session's connection open: an idle timeout of 30 s or more, and no `Connection: close` or request limit closing it sooner." infrastructure="Bind `/spin/{us}` and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. `us` may have leading zeros, and is read in decimal. Listen on 0.0.0.0 or [::]. Keep a session's connection open: an idle timeout of 30 s or more, and no `Connection: close` or request limit closing it sooner." >}}

Sessions arrive the way connections reach a real server: one after another, at a rate that rises a step at a time. Each opens a connection, makes its own number of requests on it, pausing between them, and closes it. Most send the cheap [baseline](/docs/test-profiles/h1/baseline/implementation/) GET; some send a request that costs far more CPU, `GET /spin/{us}`. The profile measures how far up the plan a server holds, and how long a cheap request waits once the server is busy.

## The /spin endpoint

`GET /spin/{us}` keeps the thread that runs the handler busy for `us` microseconds, then answers `200` with the number `us` as the body, `text/plain`:

```rust
let end = Instant::now() + Duration::from_micros(us);
while Instant::now() < end {}
```

- **Busy, on the monotonic clock.** Loop until `us` microseconds of the monotonic clock have passed since the handler started (`Instant`, `Stopwatch`, `performance.now()`, `time.Now()`). Never sleep or yield in the loop, and never answer from a cache. The request has to cost the CPU it names, and a loop on the clock costs the same in every language.
- **Where every other handler runs.** On an event loop the loop's own thread spins, and its other connections wait, as they would behind any CPU-heavy handler. Sending this route alone to a pool or a thread of its own (`spawn_blocking`, `Task.Run`, a worker) dodges what the profile measures, and isn't allowed. A server that runs every handler on a pool or a goroutine dodges nothing: that is how it always runs.
- **`us` is 0 to 1,000,000** (a second), in decimal, and may have leading zeros: the load generator pads the number it draws to the digits of its range's top, so `/spin/050` and `/spin/05000` arrive and mean 50 and 5,000, not octal. Anything else gets any `4xx`.

## What your server must allow

- **Listen on every address.** The sessions are spread over `127.0.0.1` to `127.0.0.32` (one client address holds only about 64.5K connections to one server address and port), so a listener on `0.0.0.0` or `[::]` takes them all and one bound to `127.0.0.1` or `localhost` refuses most of them. [Validation](../validation/) checks it, and the run checks it again before it starts.
- **Keep connections open.** An idle timeout of 30 s or more, and nothing that closes a connection sooner: no `Connection: close`, no keep-alive request limit. A reconnect places the session on a thread afresh, a free rebalance, and here it costs a connect on the same machine, not the round trips and TLS handshake it costs on a real network: a server closing connections would be measured on that, not on how it spreads the connections it keeps. A pause runs past 30 s about once in 6.5 million. [Validation](../validation/#connections-kept-open) checks it. A connection closed anyway is opened again when the session's next request is due, as a browser would, and the reconnects are counted. A request whose connection closes before any of its answer came back is sent once more on a new one; lost twice, or cut off partway, it fails its session, and the window with it.
- **File descriptors and memory.** The container is started with `--ulimit nofile` at 2,097,152 (capped at the host's `fs.nr_open`) and a 96 GiB memory cap.

## How the load is run

[gcannon](/docs/load-generators/h1/gcannon/)'s session mode (0.17.0 or later) sends the sessions, arriving as a Poisson process at each step's rate. Each draws, as it arrives:

| | Weights | Mean |
|---|---|---|
| Its request, for life | the GET 80%; `/spin/{50-450}` 15%, `/spin/{1000-3000}` 4%, `/spin/{5000-15000}` 1% | 217.5 µs of spin a request |
| Its number of requests | 1-9: 20, 10-24: 20, 25: 15, 26-99: 25, 100: 15, 101-200: 5 | 46.3 (median ~25) |
| Each pause between a response and the next request | about 10 ms (a page fetching its assets) or about 2 s (a person reading), half and half | ~1 s |

A `/spin` draws its length afresh for every request. The client closes the connection after the session's last response; the longest sessions last about three minutes. Latency counts from when a request was due, so a session's first includes its connect.

A session asks for 46.3 × 217.5 µs = 10.07 ms of CPU on average, so a rate of *r* sessions a second asks for *r* × 10.07 ms of CPU a second, and *x*% of the server's 64 CPUs is *x*% × 6,355.5 sessions a second. The plan, counting the `/spin` alone (the GETs and the HTTP work on top are each server's own):

| Steps | Sessions a second | `/spin` CPU |
|---|---|---|
| 1-7 | 636, 1,271, 1,907, 2,542, 3,178, 3,813, 4,449 | 10, 20, 30, 40, 50, 60, 70% |
| 8-17 (the hold, 5 min) | 5,084 | 80% |
| 18 | 5,402 | 85% |
| 19 | 5,720 | 90% |

Each step is one 30 s window, and the windows run back to back from the first second: 19 of them, about 9.5 minutes, plus any window measured again. Nothing goes unmeasured, so errors, drops and latency while connections pile up count wherever they happen. The load still climbs smoothly: a session lives ~45 s, so the number open follows the rate a window or two behind, and reaches ~231K over the hold, ~235K requests a second. Each window reports the CPU the server used in it.

A window fails when its p99 over all requests is over 1 s, or when its sessions fail: an arrival with no free slot (gcannon holds up to 524,288 sessions at once, about twice the most the plan opens), connections or reads that error, answers that aren't 2xx, a session left unanswered the whole window. A failing window is measured once more, straight away, and the step holds if either passes. The first step that doesn't hold ends the run. One run, with no warm-up round: the first steps warm the server.

The random draws start from a fixed seed (`--seed 20261219`), the same for every entry.

## What is read on the server

At the start and the end of every window, from the server container's cgroup: its CPU time; its memory as the window ends (less the inactive file cache, as `docker stats` reports it); and the CPU time of every one of its threads, which gives the busiest thread's share of the window. A server that keeps connections on the threads that accepted them runs some threads flat out while others have time; per thread, not per CPU, since a thread that isn't pinned moves between CPUs. Runtimes whose idle workers spin, and single hot helper threads, also read as busy.

## How it ranks

On the steps held, out of nineteen, then on the GET's p99 over the hold: the worst of the 80% windows held. The board's cell reads `19/19 · 1.2 ms`, or `4/19` for an entry that stopped before the hold; its popup lists every window. The row's rps, CPU and memory are the last window held's.

## Parameters

| Parameter | Value |
|---|---|
| Requests | `GET /baseline11?a=13&b=42`; `GET /spin/{us}`, `us` drawn on every request from 50-450, 1,000-3,000 or 5,000-15,000 |
| Sessions | arriving at 10, 20 … 70% of the server's CPUs (636 to 4,449 a second), 80% for ten steps (5,084), then 85% (5,402) and 90% (5,720); up to 524,288 open |
| Server addresses | 127.0.0.1-.32, port 8080 |
| Steps | a 30 s window each, back to back from the first second; a second window for a step that fails the first |
| A step fails | p99 over 1 s, or sessions failing |
| CPU pinning | `0-31,64-95` |
| Load generator | gcannon 0.17.0 or later, session mode (`--session-rate 636,1271,1907,2542,3178,3813,4449,5084,5084,5084,5084,5084,5084,5084,5084,5084,5084,5402,5720 --session-mix 80,15,4,1 --session-requests 1-9:20,10-24:20,25:15,26-99:25,100:15,101-200:5 --session-think 10ms:50,2s:50 -c 524288 -t 64 -d 30s --ramp-p99 1s --ramp-tries 2 --addr-span 32 --seed 20261219`) |
| Runs | 1 |
| Scored | no (reference) |
