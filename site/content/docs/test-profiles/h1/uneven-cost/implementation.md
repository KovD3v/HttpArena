---
title: Implementation Guidelines
seo_title: "Uneven Cost Benchmark: Implementation Guide"
description: "How the uneven cost profile runs: the /spin endpoint, two windows at a fixed rate, and the costly requests moved onto two of the server's CPUs in the second."
---
{{< type-rules standard="Bind `/spin/{us}` with the framework's own router and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. Keep every connection open for the whole test: gcannon opens none after the skew, so a connection the server closes is gone." tuned="Bind `/spin/{us}` with the framework's own router and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. Keep every connection open for the whole test: gcannon opens none after the skew, so a connection the server closes is gone. How the server spreads connections over its threads, and when it moves them, may be tuned: that is what the profile measures. The spin itself may not." engine="Bind `/spin/{us}` with the framework's own router and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. Keep every connection open for the whole test: gcannon opens none after the skew, so a connection the server closes is gone." infrastructure="Bind `/spin/{us}` with the framework's own router and run it where every other handler runs: loop on the monotonic clock until `us` microseconds have passed, with no sleeping, yielding or caching, and no pool or thread of its own for this route. Keep every connection open for the whole test: gcannon opens none after the skew, so a connection the server closes is gone." >}}

Every connection sends one of two requests: the [baseline](/docs/test-profiles/h1/baseline/implementation/) GET `GET /baseline11?a=13&b=42`, or the costly one, `GET /spin/5000`.

## The /spin endpoint

`GET /spin/{us}` keeps the thread that runs the handler busy for `us` microseconds, then answers `200` with the number `us` as the body, `text/plain`:

```rust
let end = Instant::now() + Duration::from_micros(us);
while Instant::now() < end {}
```

- **Busy, on the monotonic clock.** Loop until `us` microseconds of the monotonic clock have passed since the handler started (`Instant`, `Stopwatch`, `performance.now()`, `time.Now()`). Never sleep or yield in the loop, and never answer from a cache. The profile measures where CPU-heavy requests land, so this one has to cost the CPU it names, and a loop on the clock costs the same in every language: real work, compression say, costs a different amount in each.
- **Where every other handler runs.** On an event loop the loop's own thread spins, and its other connections wait, as they would behind any CPU-heavy handler. Sending this route alone to a pool or a thread of its own (`spawn_blocking`, `Task.Run`, a worker) dodges what the profile measures. A server that runs every handler on a pool or a goroutine dodges nothing: that is how it always runs.
- `us` is 0 to 1,000,000 (a second). Anything else may be refused with a `4xx`.

## How it works

1. [gcannon](/docs/load-generators/h1/gcannon/) opens 64,000 keep-alive connections, at most 64 first connects in flight per thread, and paces each at 4 requests a second, 256,000 a second in all, latency measured from when each request was due. A connection that falls behind skips the requests it missed rather than sending them all once it is answered again: it never owes more than one, so a window counts what was offered in it. 1,024 of them, picked so that they fall on the server's CPUs at random, send `/spin/5000`; the rest send the GET.
2. After 5 s it measures a 10 s window, the **even** window.
3. It reads which CPU answers each connection, as for [UNEVEN-CON](/docs/test-profiles/h1/uneven-con/implementation/#which-cpu-answers-a-connection), with every connection sending the GET in a closed loop for those few seconds. At the paced load a server has CPU to spare, and threads it hasn't pinned move from CPU to CPU, so a reading would name no thread; busy, each thread stays on its CPU.
4. Then 1,024 connections placed on two of the server's CPUs, 512 on each and on two different cores, take `/spin/5000`, and every other connection sends the GET, the ones that sent `/spin` before included. Nothing goes quiet, and every connection goes back to its pace.
5. 60 s later it measures the same window again, the **skewed** window. Its rps is the row's. A server that balances has had the time to, so the window's latencies are the ones after it has, not the move.

Each thread is offered about as many requests a second in both windows, but in the skewed window two of them are also offered 512 × 4 × 5 ms = 10.24 s of CPU a second, ten times what a thread has. In all, `/spin` asks for about 20 s of CPU a second in both windows, a third of the server's 64 CPUs. A connection that can't be placed on a CPU sends the GET.

## What it shows

The board ranks entries on `/spin`'s share of the rate it was offered in the skewed window (`spin_ratio`), to two decimals, then on `/spin`'s p99. The row keeps that p99 for both windows. Its rps is the skewed window's, out of 256,000 offered (`rate_ratio`). `/spin` is 1.6% of the offered rate, so rps stays near 256,000 even for a server that answers a tenth of `/spin`. What the share shows:

- **A server that moves no connections**, with one event loop per CPU each keeping its own, answers about a tenth of the `/spin` requests on the two loops, later and later: the p99 grows by seconds over the window, and the GETs that share those loops wait with them.
- **A server that balances on requests per second** does no better. Its two overloaded threads answer *fewer* requests than the rest, so a rule that unloads the threads with the most requests never picks them.
- **A server that balances on the time its threads spend working** sees two threads busy all the time next to threads mostly idle, and moves connections off the two. It has the 60 s before the second window to do it.
- **A server whose threads take requests from any connection**, through work stealing or a shared queue, never piles the costly requests on two threads.

The server's CPU is read from its cgroup over each window, as for UNEVEN-CON. Both windows offer the same work, so a server that keeps up uses about the same CPU in both, and one that falls behind uses less in the second: the `/spin` requests it doesn't get to cost nothing.

## Parameters

| Parameter | Value |
|-----------|-------|
| Requests | `GET /baseline11?a=13&b=42`; `GET /spin/5000` on 1,024 connections |
| Connections | 64,000; at most 64 first connects in flight per thread, and up to 60 s for all of them to open |
| Rate | 4 requests a second on each connection, 256,000 in all |
| Pipeline | 1 |
| Requests per connection | unlimited |
| Load before the first window | 5 s |
| Windows | 10 s each: even, then skewed |
| `/spin` before the skew | 1,024 connections, spread over the server's CPUs |
| `/spin` after the skew | 1,024 connections on two of the server's CPUs, 512 on each, on two different cores |
| Wait before the second window | 60 s |
| CPU pinning | `0-31,64-95` |
| Load generator | gcannon 0.16.1 or later (`--rate 256000 --no-catch-up --skew-keep 2 --skew-active 1024 --skew-cost --skew-settle 60s --skew-cpus 0-31,64-95`) |
| Runs | 1 (`UNEVEN_COST_RUNS`), after a warm-up round of the same load that is not kept, so a JIT or a garbage-collected heap is measured warm |
| Scored | no (reference) |
