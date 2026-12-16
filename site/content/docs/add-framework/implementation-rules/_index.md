---
title: Implementation Rules
seo_title: "Implementation Rules by Entry Type"
description: "Every entry declares a type in meta.json. Learn which rules apply to framework, engine, infrastructure and experimental entries, and how each is ranked."
weight: 5
rules: all
---

Every entry declares a **type** in `meta.json` - what it is and how it is ranked. The split is about what the entry *is*, not how featureful it is: a server applications are written against is a framework entry however thin, and the framework tiers then grade how production-proven it is. Framework entries (Flagship / Emerging / Experimental) additionally declare a **mode** (Standard or Tuned). The rules on [Every Entry](all-entries/) apply to all of them; each type and mode adds its own.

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

1. A released reverse proxy or static-file server, run from its own configuration, that answers the benchmark's endpoints only through modules loaded the way the server documents, is **infrastructure**. Endpoints written in a general scripting layer it embeds - Lua, PHP, mruby - make it a framework entry.
2. Handlers written directly against a protocol interface - WSGI, ASGI, Rack, Ring, FastCGI - or a server written for the entry, make it an **engine**.
3. Anything else is a **framework** entry: a runtime's built-in server and a low-level server library people ship services on included. Its tier is then a question of how proven it is in production.

