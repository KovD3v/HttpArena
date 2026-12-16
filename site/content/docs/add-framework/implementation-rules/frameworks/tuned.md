---
title: Tuned
seo_title: "Tuned Mode Rules"
description: "Tuned mode allows non-default configuration, experimental flags and optimizations beyond what a framework ships with by default."
weight: 2
rules: tuned
---

Tuned mode (`mode: tuned`) gives a framework entry more freedom. It can use non-default configurations, experimental flags, and optimizations that go beyond standard framework usage. Tuned entries are marked with a ring on the leaderboard and shown alongside standard ones.

## What is allowed

- Any JSON library, well-established or not (simd-json, sonic-json, etc.)
- Custom buffer sizes and TCP socket options
- Experimental or unstable framework flags
- Custom thread pools and worker configurations
- Non-default GC settings without documentation requirement, as long as the collector runs: no collector that never collects (Epsilon, `GOGC=off`), and no setting that puts collection off past a measured run
- Framework-specific performance flags not recommended for production
- Any compression approach for static files - custom compression, pre-compressed file serving, alternative compression libraries
- Pre-release versions of the runtime, the framework and its libraries
- Build options the framework ships off by default, and profile-guided optimization, including profiles trained on this benchmark's requests

## What is NOT allowed

- **Pre-computed response bodies** - serializing a fixed response at startup and returning the same bytes per request (e.g. caching a JSON blob and writing it back unchanged). The serialization + compression work is the workload; bypassing it defeats the measurement.
- **Response caching** - memoizing the full HTTP response body keyed by URL/params and replaying it. This is distinct from upstream data caching, which is allowed only where a profile calls for it: the cache-aside reads of Production Stack. Its JWT verification is never cached, and the database profiles query the database on every request.
- **Hand-rolled static file caching** - a cache assembled in the entry. The [static file rules](/docs/add-framework/implementation-rules/static-files/) bind tuned entries as they bind Standard: the cache is the framework's own and follows the disk. Pre-rendered response headers and the pre-compressed `.gz`/`.br` variants on disk are fine.

## What is still required

- The rules for [every entry](/docs/add-framework/implementation-rules/all-entries/): pinned sources, the entry's code in the repository, the mounted inputs, every response computed for its request, every request treated the same
- Must use the framework's HTTP server (not a raw socket replacement)
- The framework parses the request: the path, query string, headers and body come from its request API, never from the entry reading the raw request. Any JSON library may then read a body the framework hands over
- The framework frames the response from the status, headers and body the handler gives it; the handler does not write raw response bytes
- Must implement all endpoint specs correctly
- Must pass the validation suite
- The framework dependency must be a real, published framework: released by its maintainers through a package registry or a tagged release (a pre-release counts), not a fork made for the entry. A build-time patch to the framework is allowed when the entry's README names it and says why

## When to choose Tuned

If any Standard rule does not hold for the entry, it is tuned. If in doubt, start with standard and switch to tuned only once you add something the Standard rules do not allow.
