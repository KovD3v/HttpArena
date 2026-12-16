---
title: Engine
seo_title: "Engine Entry Rules"
description: "Rules for engine entries: HTTP implementations applications are not written against - raw sockets, low-level I/O and protocol hosts - ranked separately from frameworks."
weight: 2
rules: engine
---

Engine entries (`type: engine`) are HTTP implementations that do not do the application's HTTP work for it: raw sockets, custom parsers and low-level I/O built to show what a transport or a technique can do, protocol hosts, and servers - however widely applications are written against them - that leave routing, request parsing or response building to the application. They are not frameworks and are ranked separately. (Reverse proxies and static-file servers like nginx and h2o are classified as [Infrastructure](../infrastructure/), not Engine.)

## What qualifies as an engine

- Raw TCP socket servers with custom HTTP parsing
- Direct io_uring or epoll implementations
- Application-server hosts, where your code is written against a protocol interface rather than the server's own API - a WSGI or ASGI server, a Rack handler
- A runtime's built-in HTTP server - `node:http`, `Deno.serve`, `Bun.serve`, Go's `net/http` - and low-level server libraries: servers that leave routing, request parsing or response building to the application
- An entry that would otherwise be a framework but writes its own JSON or TLS, or - when it is new - cannot run every scored profile of a family it enters

## What does not

A server that routes requests, hands the handler the request already parsed and builds the response is a [framework](../frameworks/) entry, however young it is: its tier says how proven it is.

## Rules

- Must implement the endpoint spec correctly: a profile's contract binds an engine in full, and only how the engine meets it is free
- Must pass the validation suite
- The rules for [every entry](/docs/add-framework/implementation-rules/all-entries/) apply: pinned sources, the entry's code in the repository, the mounted inputs, every response computed for its request, every request treated the same
- No other restrictions on implementation approach, with one exception: on the static profiles, file contents may be served from memory only through the engine's own static file handling, not a cache assembled in the entry, and that cache must follow the disk - replacing a file must change the next response
- Ranked separately from framework entries (flagship and emerging)
- Scored on the engine subset of the profiles - everything frameworks are scored on except JSON Compressed and JSON h2c. See [Composite Score](/docs/scoring/composite-score/#type-specific-scoring)
