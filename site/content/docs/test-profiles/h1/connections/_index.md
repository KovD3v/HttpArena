---
title: Held Connections (CON-1M)
seo_title: "Held-Connection Benchmark (CON-1M)"
description: "Grows a fleet of keep-alive connections step by step up to a million and scores how many the server holds and what holding them costs: CPU per request, memory per connection, p50 and p99 latency."
---

CON-1M holds a fleet of keep-alive connections open at once, every connection sending one request every four seconds. The other profiles keep at most 32,000 connections busy; this one keeps up to a million, mostly idle, the way a chat, push or IoT gateway does. It grows the fleet a step at a time - 1,024 connections, then 100,000 more a step, up to a million - and stops at the first step the server cannot hold, or holds with a p99 over 1 s: the score is how many it held, times what holding them cost at that step. What separates entries is how far they get and what the waiting costs: the memory each connection keeps, the CPU a request carries while the rest of the fleet sits in the poll set, and how long a request takes when it comes.

| Profile | On the board | Fleet | Rate | Load generator | Scored |
|---|---|---|---|---|---|
| `connections-1m` | CON-1M | 1,024 to 1,000,000, 100,000 more a step | one request per connection every 4s | gcannon, step ramp | Yes |

{{< cards >}}
  {{< card link="implementation" title="Implementation Guidelines" subtitle="What the listener must allow, how the load is run, what is measured, and how it is scored." icon="code" >}}
  {{< card link="validation" title="Validation" subtitle="All checks executed by the validation script for this test profile." icon="check-circle" >}}
{{< /cards >}}
