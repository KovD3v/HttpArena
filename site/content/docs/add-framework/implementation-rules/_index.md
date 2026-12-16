---
title: Implementation Rules
seo_title: "Implementation Rules by Entry Type"
description: "Every entry declares a type in meta.json. Learn which rules apply to framework, engine, infrastructure and experimental entries, and how each is ranked."
weight: 5
rules: all
---

Every entry declares a **type** in `meta.json` - what it is and how it is ranked. The split is about what the entry does: a framework entry does the application's HTTP work for it - routing, request parsing, response building - and an engine leaves that work to the application. The framework tiers then grade how production-proven a framework is. Framework entries (Flagship / Emerging / Experimental) additionally declare a **mode** (Standard or Tuned). The rules on [Every Entry](all-entries/) apply to all of them; each type and mode adds its own.

{{< cards >}}
  {{< card link="all-entries" title="Every Entry" subtitle="The rules that bind every entry, whatever its type and mode: pinned sources, the mounted inputs, responses computed per request." icon="shield-check" >}}
  {{< card link="frameworks" title="Frameworks" subtitle="Servers you write application code against, tiered by how production-proven they are. Run in Standard or Tuned mode." icon="collection" >}}
  {{< card link="engine" title="Engine" subtitle="HTTP implementations applications are not written against (raw sockets, custom parsers, WSGI/ASGI hosts). Ranked separately." icon="lightning-bolt" >}}
  {{< card link="infrastructure" title="Infrastructure" subtitle="Reverse proxies and static-file servers (nginx, Caddy, h2o) without an app framework layer." icon="server" >}}
{{< /cards >}}

## Which rules apply

An entry follows the rules for [every entry](all-entries/), then the rules of its type, and a framework entry those of its mode as well. Each profile it subscribes to adds the rule in its box for that type or mode. Where a profile's box and a type or mode page say different things, the box applies on that profile.

## Deciding the type

The type follows what the entry is, in this order:

1. A released reverse proxy or static-file server, run from its own configuration, that answers the benchmark's endpoints only through modules loaded the way the server documents, is **infrastructure**. Endpoints written in a general scripting layer it embeds - Lua, PHP, mruby - make it something other than infrastructure, and rules 2 and 3 decide what.
2. Handlers written directly against a protocol interface - WSGI, ASGI, Rack, Ring, FastCGI - a server that leaves routing, request parsing or response building to the application (a runtime's built-in server, a low-level server library), or a server written for the entry, make it an **engine**.
3. A server that routes requests, parses them and builds responses for the application is a **framework** entry; a new one also runs every scored profile of each family it enters. Its tier then grades how proven it is in production.

