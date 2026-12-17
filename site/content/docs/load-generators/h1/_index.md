---
title: HTTP/1.1
seo_title: "HTTP/1.1 Load Generation"
description: "The load generators behind the HTTP/1.1 profiles: gcannon for most workloads, wrk for the URI-rotating TLS profiles, and zrk for the fixed-rate profiles."
---

{{< cards >}}
  {{< card link="gcannon" title="gcannon" subtitle="Custom io_uring-based load generator for baseline, JSON compression, async, WebSocket and other tests." icon="lightning-bolt" >}}
  {{< card link="wrk" title="wrk" subtitle="Multi-threaded HTTP benchmark tool used with Lua rotation for static-tls and json-tls." icon="lightning-bolt" >}}
  {{< card link="zrk" title="zrk" subtitle="Constant-throughput generator that holds a fixed offered rate, with coordinated-omission correction. Drives the Latency profiles and 8Gbit." icon="lightning-bolt" >}}
{{< /cards >}}

## Answers checked while the load runs

Validation checks a server at rest. On every scored HTTP/1.1 profile the answers are checked under the load as well: while the generator runs, a checker sends the profile's own requests on connections of its own, from the generator's CPUs, a few dozen a second against the hundreds of thousands the generator sends (ten a second on Latency-10K, whose load is ten thousand), and holds every answer to what validation accepts from that endpoint. A run counts only if at least 20 answers were checked and every one was right. An answer that is not 2xx is neither checked nor counted wrong: what those cost a run is decided with the run's other status counts.

The checker reads its requests from the generator's command, so a server can't tell them from the load by what they ask: gcannon's templates, their placeholders filled the way gcannon fills them; the paths and `Accept-Encoding` of wrk's Lua script; zrk's method, headers and body.

| Profile | The checker's requests | An answer is right when |
|---|---|---|
| Baseline, Short-lived | gcannon's three templates: `a` and `b` from 100 to 999, the body from 10 to 99 | the last line of its body is the sum |
| Async | `GET /delay/10` | its body's last line is `10`, and it took 7 ms at least |
| JSON Compressed | `GET /json/{count}?m=` with counts 25, 40 and 50 and `m` from 2 to 9, `Accept-Encoding: gzip, br` | decoded by its `Content-Encoding`, its `count` and its items are the first `count` of `data/dataset.json`, each `total` price × quantity × `m` |
| JSON TLS | wrk's seven URLs, over TLS | the same |
| Latency-1M, Latency-10K, CON-1M | `GET /baseline11?a=1&b=2` | its body's last line is `3` |
| 8Gbit | zrk's body with 16 bytes changed at random places, over TLS | the body comes back byte for byte |
| Static TLS | wrk's 20 files, `Accept-Encoding: br;q=1, gzip;q=0.8` | decoded, it is as long as the file |
| Async DB | gcannon's five templates, `limit` 5 to 50 | its `count` is the limit, and every item has its rating's score, tags and active flag |
| Fortunes | `GET /fortunes` | the page has the doctype, 201 to 210 rows, the row added at request time, row 11's script escaped, and 18 to 64 KiB |

On Baseline, Short-lived and JSON Compressed the generator's requests vary, and the checker draws its own the same way: an answer kept per route, or per anything less than the whole request, is wrong for the next request, and the check sees it. Their placeholders take a new seed every round, printed in the log, so no round sends the numbers of the one before it; `ANSWER_SEED` sends one round's again. Where the generator sends fixed requests, the check catches an answer that is wrong under load. On every profile, an answer kept and served again, right or not, is against the [rules](/docs/add-framework/implementation-rules/all-entries/).

`scripts/answer_checker.py` is the checker and `scripts/lib/tools/answers.sh` runs it, with its minimum (`ANSWER_CHECK_MIN`) and the seed. The [JSON](/docs/test-profiles/h1/json/implementation/) profile has a checker of its own, `scripts/json_checker.py`, under the same rule.
