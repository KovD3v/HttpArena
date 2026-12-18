## How it works

1. **Vote for the language.** The [poll](https://polls.genhttp.run/p/jb4uv7fqdp) picks the one language every entry is written in. It closes when the hackathon starts, on {{start}}.
2. **{{dates}}: build it.** Write the fastest server you can for the HTCPCP test below, in that language, any way you like: your own parser, a library, a framework. Put it in `frameworks/<name>/` of your clone of HttpArena, with a Dockerfile and a `meta.json` that lists `htcpcp` in its tests, and try it on your own machine: `./scripts/validate.sh <name>` checks every rule, and `HK_CONNS=256 ./scripts/benchmark.sh <name>` measures it with fewer connections than the bench host uses. The [quick start](#start) walks through it.
3. **Open your pull request whenever you like, until {{deadline}},** and tick *Allow edits from maintainers*. Validation runs on it straight away. Comment `/benchmark` on it to get a run on the bench host; the numbers come back as a comment. Push as often as you like until {{deadline_time}}; later commits don't count.
4. **Your code is public in a pull request.** To keep it to yourself until the end, send it compiled: a Dockerfile that starts `FROM` a public linux/amd64 image of yours with the built server in it, pinned by digest, as in `FROM ghcr.io/you/teapot@sha256:…`. The digest ties the image to a commit, so an image pushed after {{deadline_time}} doesn't count either. Make the source public by {{results}} (a link in the pull request is enough) so anyone can check the language and the rules. An entry whose source isn't public by then isn't ranked.
5. **At {{deadline_time}} on {{deadline_day}} the pull requests are merged, and every entry is benchmarked again**, back to back on the same machine. Those are the numbers in [the results](#results), on {{results}}, ranked by requests per second. An entry that fails validation isn't ranked.

The rules every HttpArena entry follows still apply: each response is computed for its request, nothing is cached, and the benchmark's requests are treated like any others. See [Rules for every entry](/docs/add-framework/implementation-rules/all-entries/).

## The test: HTCPCP

[RFC 2324](https://www.rfc-editor.org/rfc/rfc2324), the Hyper Text Coffee Pot Control Protocol, is the April Fools' RFC of 1998 that gave the web `418 I'm a teapot`. Your server is the coffee pot. Every request brews:

```http
BREW /pot-3 HTTP/1.1
Host: localhost:8080
Content-Type: message/coffeepot
Accept-Additions: Skim;q=0.5, Whisky, Vanilla;q=0.8
Content-Length: 5

start
```

```http
HTTP/1.1 200 OK
Content-Type: text/plain
Safe: no
Content-Length: 21

Whisky, Vanilla, Skim
```

- **Method:** `BREW` or `POST`. The RFC says a pot MUST accept both, equivalently.
- **Content type:** `message/coffeepot` or `application/coffee-pot-command`. The RFC requires the first in section 4 and names the second in section 2.1.1, so a pot accepts both.
- **Body:** `start` or `stop`.
- **Target:** `/pot-N`, or a coffee URI in absolute form, `<scheme>://localhost:8080/pot-N`, where the scheme is any of the RFC's 23 words for coffee, listed below.
- **The teapot:** `pot-0` is a teapot. Every request to it gets `418 I'm a teapot`, with the body `short and stout`, whatever else it asks for.
- **Additions:** `Accept-Additions` lists what goes in the cup, each with an optional `;q=` weight from 0 to 1 (1 when left out), with optional spaces around `,` and `;`. A name that isn't on the RFC's menu gets `406 Not Acceptable`, with the menu as the body: `Cream, Half-and-half, Whole-milk, Part-Skim, Skim, Non-Dairy, Vanilla, Almond, Raspberry, Chocolate, Whisky, Rum, Kahlua, Aquavit`. That includes sugar: the RFC mentions sweeteners but never names one.
- **The coffee:** anything else gets `200 OK`. For `start`, the body is the additions with a q above 0, highest q first, equal weights in the order they were asked for, joined by `, `. With no additions, the body is `black`. For `stop`, the body is `stopped`.
- **Safe:** every `200` carries a `Safe` header: `no` when the additions include alcohol (`Whisky`, `Rum`, `Kahlua` or `Aquavit`, with a q above 0), otherwise `if-user-awake`.

Every body is `text/plain`. The load generator, gcannon, sends 256 different requests over 4,096 keep-alive connections, 25 requests to a connection, with the pots and the weights drawn again for every request. A quarter of them go to the teapot or ask for something off the menu, and those count too: requests per second is every right answer, whatever its status.

The 23 coffee schemes, byte for byte as section 3 of the RFC writes them, mistakes included: `caf%C3%E8` isn't valid UTF-8, and `%4Baffee` isn't a valid URI scheme. The RFC encoded the K on purpose, since "capitalization is important for German".

```text
koffie
q%C3%A6hv%C3%A6
%D9%82%D9%87%D9%88%D8%A9
akeita
koffee
kahva
kafe
caf%C3%E8
%E5%92%96%E5%95%A1
kava
k%C3%A1va
kaffe
coffee
kafo
kohv
kahvi
%4Baffee
%CE%BA%CE%B1%CF%86%CE%AD
%E0%A4%95%E0%A5%8C%E0%A4%AB%E0%A5%80
%E3%82%B3%E3%83%BC%E3%83%92%E3%83%BC
%EC%BB%A4%ED%94%BC
%D0%BA%D0%BE%D1%84%D0%B5
%E0%B8%81%E0%B8%B2%E0%B9%81%E0%B8%9F
```

## FAQ

### I've never sent a pull request. Is this for me?

Yes. The [quick start](#start) goes from a fork of HttpArena to an open pull request, and every check that runs on the pull request is one you can run on your own machine first. Stuck? Ask on [Discord](https://discord.gg/H84B5ZqDXR).

### Can I use a framework?

Yes: your own parser, a library or a framework, anything in the poll's language. The rules every HttpArena entry follows still apply: each response is computed for its request, and nothing is cached.

### Do I have to show my code?

Not until the end. A pull request is public, and so is the code in it. To keep yours to yourself, send it compiled: a Dockerfile that starts `FROM` a public linux/amd64 image of yours, pinned by digest. Make the source public by {{results}} (a link in the pull request is enough), or the entry isn't ranked.

### How do I test on my own machine?

`./scripts/validate.sh <name>` builds your image, starts it and runs the checks the pull request runs: each rule, all 23 coffee schemes, then 400 random requests. It needs Docker and Python 3. `HK_CONNS=256 ./scripts/benchmark.sh <name>` sends the bench host's requests over fewer connections; it needs Linux and [gcannon](https://gcannon.org), and `SKIP_TUNE=true` in front of it leaves your machine's network settings alone.

### What machine runs the final benchmark?

The bench host every HttpArena result comes from, an AMD Ryzen Threadripper PRO 3995WX with 64 cores: your pot gets half of it, and gcannon the other half. See [Hardware](/docs/hardware/).

### What counts, and what doesn't?

Every right answer counts, whatever its status: a 418 from the teapot or a 406 for sugar counts like a 200. An entry that answers a rule wrong fails validation, and isn't ranked. See [Rules for every entry](/docs/add-framework/implementation-rules/all-entries/) for what an entry may not do, such as caching answers.

### How is it ranked?

By requests per second in the final run. At {{deadline_time}} on {{deadline_day}} the pull requests are merged, and every entry is benchmarked again, back to back on the same machine: a warm-up, then three measured runs of 10 seconds, the best one kept. The p99 latency is shown beside it but doesn't rank.
