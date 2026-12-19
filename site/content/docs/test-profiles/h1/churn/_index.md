---
title: Churn (CHURN)
seo_title: "Connection Churn Benchmark"
description: "Sessions arrive at a rising rate, each for its own number of requests, some far costlier than others, up to 90% of the server's CPUs: how far up a server holds, and how long a cheap request waits once it is busy."
---

Connections reach a real server one after another, each for a while, and some ask for far more CPU than others. This profile sends them that way, and shows how a server spreads the work over its threads. One that keeps every connection on the thread that accepted it lets some threads pile up while others have time to spare, and a cheap request waits behind the costly ones queued on its thread. One that hands work to whichever thread is free keeps its threads level.

- **Sessions:** 80% send the baseline GET, 15% a `/spin` of about 250 µs of CPU, 4% about 2 ms, 1% about 10 ms. Each makes 1 to 200 requests, 25 at the median, pausing about 10 ms or about 2 s between them.
- **Plan:** sessions arrive at 10, 20 … 70% of the server's 64 CPUs, then 80% for ten steps (the hold, 5 minutes), then 85% and 90%. Each step is a 30 s window, back to back from the first second, so errors and drops anywhere count: about 9.5 minutes in all. Sessions live ~45 s, so the number open climbs smoothly with the rate, to ~231K over the hold.
- **A step holds** when its p99 stays within 1 s, in up to two windows, and its sessions don't fail. The first step that doesn't hold ends the run.
- **Ranked** on the steps held, then on the GET's p99 over the ten 80% windows. Reference-only: not in the composite.

{{< cards >}}
  {{< card link="implementation" title="Implementation Guidelines" subtitle="The /spin endpoint, what an entry must allow, how the load is run and what is read on the server." icon="code" >}}
  {{< card link="validation" title="Validation" subtitle="The checks validate.sh runs for this profile." icon="check-circle" >}}
{{< /cards >}}
