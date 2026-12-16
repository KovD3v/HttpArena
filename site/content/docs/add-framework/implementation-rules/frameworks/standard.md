---
title: Standard
seo_title: "Standard Mode Rules"
description: "Standard mode measures a framework in its default configuration, with no experimental flags, reflecting what developers get out of the box."
weight: 1
rules: standard
---

Standard is the default mode for a framework entry (`mode: standard`). It measures what the framework gives you out of the box, the way developers actually use it in real applications - documented APIs, production-grade settings, and standard libraries.

## Use framework-level APIs

If a framework provides a documented, high-level way to accomplish a task, the benchmark implementation **must** use it. Bypassing the framework to hand-roll a faster solution is not permitted. Documented means shown in the framework's documentation, API reference or official examples for the version the entry pins. Where a framework offers a leaner API beside its main one - one that leaves features out to run faster - using it makes the entry tuned.

{{< tabs items="Good,Bad" >}}

{{< tab >}}
```python
# Use the framework's built-in parameter binding
@app.get("/baseline")
def baseline(a: int, b: int):
    return str(a + b)
```
{{< /tab >}}

{{< tab >}}
```python
# Manually parse query string for speed
@app.get("/baseline")
def baseline(request):
    qs = request.url.query.encode()
    a = fast_parse_int(qs, b"a=")
    b = fast_parse_int(qs, b"b=")
    return custom_serialize(a + b)
```
{{< /tab >}}

{{< /tabs >}}

## Settings must be production-documented

Non-default configuration is allowed **only if the framework's or the runtime's own documentation recommends it for production**. That documentation is what the project publishes for its users: its documentation site, its README, its deployment guides. A setting that is only *described* somewhere - an API reference entry, a doc comment, a CHANGELOG line, a source comment, an answer in an issue - is not recommended for production, and neither is one documented as being for benchmarks.

Build options are settings too. A compile-time option the framework ships off and documents for benchmarking - a benchmark mode, or flags that strip logging, security headers or keep-alive limits - is not a production setting. Neither is profile-guided optimization from a profile collected by running this benchmark's requests against the entry. The release build the framework documents (`--release`, `-O2`, its production profile) is.

**Allowed:**
- GC settings recommended in production deployment guides
- Worker/thread counts matching available CPU cores
- Connection pool sizes for the environment
- The framework's documented release build

**Not allowed:**
- Undocumented flags found by reading framework source code
- Experimental or unstable options that trade safety for speed
- Settings that disable buffering, validation, or error handling
- Build options the framework ships off for production, and profiles for profile-guided optimization trained on this benchmark's requests
- Unless they are the framework's defaults: TCP_NODELAY, the order of TLS cipher suites, HTTP/2 stream and window limits, I/O buffer sizes and backpressure, and lending or reusing request body buffers
- An allocator written for benchmarking. Production allocators (mimalloc, jemalloc) are fine

## Released versions, used as released

The runtime, the framework and every library are released versions: no preview, alpha, beta, release-candidate, nightly or snapshot build, however much faster it is. A version is released when its project publishes it as stable through its normal channel - a package registry, a tagged release, an official image without a pre-release tag.

The framework is built the way it is released: no patches to its source, no fork, no copy changed for the benchmark. A fix the entry needs goes to the framework first, and the entry takes it with the release that ships it.

[Tuned](../tuned/) entries may use pre-release versions.

## Use standard libraries and drivers

If the ecosystem has a well-established, production-grade library for a task (database driver, JSON serializer, template engine, TLS stack), use it. Experimental or hand-rolled alternatives solely for benchmark performance are not permitted.

A library is well-established when it is the language's standard library, the one the language's major frameworks use by default, or one with a record of production use well beyond this framework and this entry: projects that depend on it, releases that predate the entry, and maintainers of its own.

JSON is serialized by the framework's own default serializer or the language's main one, and the whole body goes through it. Postgres is reached through an established driver with raw SQL - no ORM; a framework's own driver or a pipelining client makes the entry tuned.

**Exception:** a library the framework bundles - shipped and documented as part of the framework - or officially recommends is acceptable. The recommendation does not cover a library written by the framework's own authors around the benchmark: a library they publish beside the framework counts only if it is well-established on its own terms. A feature of the framework itself is its API, and [Use framework-level APIs](#use-framework-level-apis) applies to it instead.

## Static files: the cache is the framework's, not the entry's

For the static file tests an entry may serve file contents out of memory. Caching
is not the thing being excluded - the operating system caches these files anyway,
and after the first read the bytes are in RAM whatever the entry does. Two things
are required instead.

**The cache must be the framework's own.** A documented static file handler, with
whatever caching and invalidation it comes with, is fine - if it passes validation
it counts, and what it does internally is its business. What is not allowed is a
cache assembled in the entry: reading the directory into a map at startup, holding
pre-loaded buffers, mapping the files by hand. Moving that code behind a function
name does not change what a user of the framework actually gets, and what a user
gets is what these numbers are meant to report.

**The cache must follow the disk.** Replace a file and the next response must
carry the new bytes. Nothing fills the cache ahead of the requests either, not
even the framework's own: no file is read at startup to warm it. A cache that is filled once and never revalidated is serving
something the filesystem no longer contains, which is not serving files - it is
replaying them.

Memory-mapping sits on the same footing. It is fine when the framework's static
handler does it and the mapping tracks the file; it is not fine when the entry
maps the directory at startup and serves whatever it captured, because a mapping
keeps pointing at the inode it was opened on and files are normally changed by
being replaced.

This applies to Standard, Tuned and Engine entries alike. Infrastructure entries
(reverse proxies and static-file servers) are exempt from the first requirement as
well: configuring a cache is the job that tier is measuring.

## Static file compression

Compression of static files is optional but recommended for better results. All static file requests include `Accept-Encoding: br;q=1, gzip;q=0.8` - frameworks that compress will naturally benefit from reduced I/O.

**Standard rule:** compression must use the framework's standard middleware or built-in static file handler (e.g., Nginx `gzip on`/`gzip_static on`, ASP.NET response compression middleware, Express `compression()` middleware). No handmade compression code.

Pre-compressed files (`.gz`, `.br`) are available on disk alongside the originals,
and **serving them is allowed for every entry type**. Use the framework's own
feature where it has one (e.g. Nginx `gzip_static`/`brotli_static`, ASP.NET
`MapStaticAssets`, Hono `serveStatic({ precompressed: true })`); where it has
none, select the variant in the entry off `Accept-Encoding`. Those bytes already
exist on disk, so choosing one is a file read, not compression - which is why it
is allowed here while compressing by hand is not. The response must carry the
original file's `Content-Type` and the matching `Content-Encoding`.

What is still out is a **static handler** written for this benchmark. The cache
must be the framework's own and must follow the disk, and nothing may be
compressed at runtime by code in the entry. The line is what the framework gives
you, not what can be written against it: whatever a framework's own static
handler does internally is its business - if it passes validation, it counts.

Tuned entries may compress by hand. The cache rules above bind them as they bind
Standard.

## Deployment-environment tuning

Adapting to the benchmark hardware is permitted:
- Worker, process and acceptor counts, read from the CPUs the container gets when the server starts, never hard-coded
- One process per core on SO_REUSEPORT, where the runtime needs it to use every core
- The listen backlog
- Connection pool sizes
- Memory limits for the container

The boundary is: **adapt to the environment, do not exploit it.**
