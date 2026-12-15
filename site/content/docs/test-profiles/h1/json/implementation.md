---
title: Implementation Guidelines
seo_title: "JSON Round-Trip Benchmark: Implementation Guide"
description: "Endpoint contract, the JSON Patch every request carries, what a posted document may hold, the limits an entry must accept, and the run plan of the dynamic JSON round-trip benchmark."
---
{{< type-rules standard="Must read the body with the framework's own request binding or its standard JSON library into that library's document model (its dynamic JSON type: JsonNode, map[string]any, serde_json::Value and the like), apply the patch to that document, in the entry's own code or with a JSON Patch library that changes that document model, reorder the arrays in it, and write the response from it with the framework's standard JSON serializer. Every request is parsed and serialized in full: no caches of bodies, parsed documents or responses, nothing spliced into the response from the request's text, and nothing that recognizes the benchmark's requests or the load generator." tuned="May use any JSON library, a zero-copy one included, and framework-specific optimizations. The whole body must be parsed into a data structure that holds every value, its strings unescaped, and the patch applied to that structure, before the response is written, and the response serialized from that structure, on every request: no caches of bodies, parsed documents or responses, no object, array or string spliced into the response from the request's text, and nothing that recognizes the benchmark's requests or the load generator." engine="May read and write JSON however it likes, but must answer any document and patch within the contract below, every request in full: no kept answers, nothing spliced into the response from the request's text, and nothing that recognizes the benchmark's requests or the load generator." >}}

The client POSTs a JSON document over HTTP/1.1 on port 8080, with a JSON Patch for it, and the document's structure is not known in advance: the benchmark's 4,096 requests have thousands of structures between them, and validation draws new ones on every run. The server parses the body into its dynamic JSON type, applies the patch to the document, reorders every array in it by `k`, a number in the request's URL, and sends the document back. There is no class to bind it to: the test measures reading, changing and writing JSON whose structure only the data knows.

## How it works

1. The server listens on **port 8080**, serving HTTP/1.1
2. On each `POST /json?k=<k>` with `Content-Type: application/json`, the server:
   - parses the body, `{"doc": <document>, "patch": <JSON Patch>}`, into a document model
   - applies the patch to the document, its operations in order (see [applying the patch](#applying-the-patch))
   - reverses every array in the document, at every depth, and then rotates it right by `k` places (`k` modulo the array's length)
   - serializes the document and responds `200` with `Content-Type: application/json`
3. A body that is not valid JSON gets a `4xx`

`k` is a whole number from 0 to 999,999,999. The document is a JSON object or array. The body's two members can come in either order, and the answer is the document alone. Objects keep their members as they are: their order is free. Nothing is read from disk: everything the server needs is in the request.

## Applying the patch

The patch is an [RFC 6902](https://www.rfc-editor.org/rfc/rfc6902) JSON Patch: an array of operations, applied to the document one after another. It uses three of RFC 6902's operations:

| Operation | On an object | On an array |
|-----------|--------------|-------------|
| `add` | sets the member: a new one, or over the one there | puts the value in at the index, the elements from there on moving up one; the index `-` puts it at the end |
| `remove` | removes the member | removes the element, the ones after it moving down one |
| `replace` | replaces the member's value | replaces the element |

`add` and `replace` carry a `value`, any JSON value: its arrays are reordered by `k` with the rest of the document. Each operation's `path` is a [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), a `/` before each key or index, with `~` in a key written `~0` and `/` written `~1`. Read `~1` before `~0`: `~01` is the key `~1`. On an object a token is a key, even `0` or `-`; on an array it is an index.

Each path is read on the document the operations before it left. Once an element is put in at index 2, what was at 2 is at 3 for the next operation, and an operation can go into an object or an array that an earlier one put there. Every operation applies: its path leads to a member or element that is there (for `add`, to the object or array the value goes into), and no path is the root's.

This is what keeps a document that can only be read out of the test. Members and elements come and go, values change type, and each operation depends on the ones before it, so the answer can't be written from the document as it was sent. A layer that keeps the changes over a document that can't be changed does the same work; whether an entry's document is its library's own model is for the type rules above to say, not for the test. A JSON Patch library that changes the document in its own model may apply the patch, and so may the entry's own code: on any dynamic JSON type that can be changed, the three operations take a few dozen lines.

## Reordering the arrays

Once the patch is applied, reverse each array, then move its last `k mod n` elements to the front, where `n` is its length. An array of fewer than two elements stays as it is. With `k = 1`, `[a, b, c, d]` reversed is `[d, c, b, a]`, and rotated right by one, `[a, d, c, b]`; with `k = 2`, `[b, a, d, c]`.

Every array is reordered the same way, wherever it is: arrays inside objects, inside other arrays, and the root itself when it is an array. The order of operations within one array doesn't matter, as long as each array's own elements end up reordered once.

This is what makes the answer impossible to write without holding the document: a request can't be answered by copying its bytes, or by converting it a token at a time as it is read, because an array's first element in the answer is one read near its end. And because `k` and the ids change with every request, a whole answer can't be kept for the next one. Keeping less than that, such as a parsed document or an answer with its numbers taken out, the type rules forbid: the benchmark sends 4,096 templates over and over, so the test itself can't tell such a cache from the work.

## Request

```
POST /json?k=2 HTTP/1.1
Content-Type: application/json
Content-Length: 300

{"doc":{"version":4,"tags":["a","b","c","d"],"orders":[{"uid":482913077,"lines":[1,2,3]},{"uid":731004512,"lines":[]}]},"patch":[{"op":"add","path":"/tags/1","value":"x"},{"op":"remove","path":"/tags/3"},{"op":"replace","path":"/version","value":5},{"op":"add","path":"/orders/1/paid","value":true}]}
```

## Response

```json
{"version":5,"tags":["x","a","d","b"],"orders":[{"uid":731004512,"lines":[],"paid":true},{"uid":482913077,"lines":[2,1,3]}]}
```

The patch first: `"x"` went in at index 1, so the `"c"` that was at 2 was at 3 when the next operation removed it. Then every array reordered, and every other value as it was sent: integers stay integers, the strings themselves, `true` and `null` themselves. The next body may have an array at its root or its records keyed by their ids, and none of these keys.

Key order and whitespace are free, a number may be written in any notation that reads back as the same number, and non-ASCII may come back as UTF-8 or as `\u` escapes. Nothing else may change.

## What a document may hold

Nothing about the structure is fixed: an entry must not assume any key, type or shape, and the same key can hold a number in one object and a string, an array or an object in the next. What every document keeps to:

| What | Rule |
|------|------|
| Root | an object or an array |
| Nesting | up to 32 levels of objects and arrays in the document, before the patch and after it; the body nests one level deeper |
| Keys | any string but `__proto__`: empty, non-ASCII, escaped, `"0"`, `"$ref"`, `"-"`, and keys that differ only in case (`Name` and `name` are two keys). No object repeats a key. |
| Integers | written without a fraction or an exponent, within ±(2^53 − 1), so JavaScript's numbers hold them exactly. Use 64-bit integers, not 32-bit ones. |
| Other numbers | always have a fraction, so they are never whole: `2.0` and `1e5` are never sent. They come back as the same double. |
| Strings | any length and content, `\u0000` included, sent as UTF-8 or as `\u` escapes, sent back as the same strings |
| `true`, `false`, `null` | come back as they were: `true` is not `1`, and a `null` is not left out |
| `{}` and `[]` | come back as they were: an empty object stays an object |
| Patch | `add`, `remove` and `replace` operations, every one of which applies; their values keep to the rules above |
| Body | up to 1 MiB |

An integer comes back as an integer and a fraction as a fraction: `2` written back as `2.0` fails. Because no whole number is ever sent with a fraction or an exponent, a parser that reads every number as a double (JavaScript, Go's `any`) writes each one back as the kind it came as.

Some defaults stop short of this. Raise them or go around them:

- Express's `express.json()` takes 100 KB and Spring WebFlux 256 KB: raise the limit to 1 MiB.
- ASP.NET Core's minimal API binding of a `JsonNode` parameter builds its objects with the web defaults, whose keys are case-insensitive: an object holding both `Name` and `name` fails. Read the body with `JsonNode.Parse` instead. A `JsonElement` is read-only, so the arrays can't be reordered in it.
- System.Text.Json stops at 64 levels and Ruby's `JSON.parse` at 100: both above the body's 33, but a lower limit of your own fails.
- Lua's `cjson` writes an empty array as `{}`, and numbers with 14 significant digits, unless told otherwise (`decode_array_with_array_mt(true)`, `encode_number_precision(16)`). PHP's `json_decode($body, true)` turns `{}` and `{"0": …, "1": …}` into arrays: use object mode.
- A serializer set to leave out nulls or default values drops fields.
- Go's `github.com/evanphx/json-patch/v5` gets a path with an empty key inside it (`//`) wrong; its v4 gets it right.
- In System.Text.Json a node belongs to one parent: take a patch's value out of the patch (or copy it) before putting it in the document.
- In Go, a slice an element goes into or comes out of is a new slice: put it back in its parent.
- In JavaScript, look for a member with `Object.hasOwn`, not `in`: `toString` and `constructor` are keys like any other here.

## Parameters

| Parameter | Value |
|-----------|-------|
| Endpoint | `POST /json?k=<k>` on port 8080, HTTP/1.1 |
| Requests | 4,096: a document of 2 to 24 KiB, with thousands of structures between them (one to four record types in each, from keys no list holds), and a patch of 5 to 20 operations |
| `k`, and every record's id | a random 9-digit number on every request, as wide every time, so the work is the same on every run. Every round, the warm-up too, draws a seed of its own and prints it, so no round sends another's numbers again |
| Requests per connection | 25, then the connection closes and a new one moves on to the next request |
| Connections | 4096 |
| Warm-up | 1 round of 15 s, not measured |
| Runs | 3 of 15 s, the best kept |
| Checked under load | while each run goes, answers are checked as validation checks them; one wrong answer and the run does not count |
| Load generator | gcannon 0.15.0 or later |

The documents wrap their records four ways, in turn: an array at the root, an object holding the list, the list one level further down, and an object keyed by the records' ids. A third of the bodies carry their non-ASCII text as `\u` escapes. Each patch is drawn on its document: an operation goes where a random walk down the document stops, and often the next goes to the same object or array, or into the value the last one put in. Read on the document as it was sent, nearly nine patches in ten give a wrong answer.

`scripts/json_bodies.py` makes the requests, from a fixed seed with a generator of its own, so they are the same bytes on every machine. It writes them into `requests/json/` before the profile runs, and checks them against the fingerprint of the corpus the profile measures: a run never measures another corpus than this one. Changing the workload means changing the generator, writing the corpus again and recording its new fingerprint. Validation draws its documents and patches from the same generator, and both checks take the right answer from it: the patch, then the arrays.

## Checked while the benchmark runs

Validation checks a server at rest. While each run goes, `scripts/json_checker.py` sends requests a server can't tell from gcannon's: the same templates, the same headers, the placeholders filled the same way, and one template for all 25 requests of a connection, sent back to back. A few dozen a second, against hundreds of thousands. Every answer is compared, value by value, to the document its request carried, patched and reordered by its `k`. A run counts only if at least 20 answers were checked and every one was right: a server that answers validation one way and the load another gets no result.

## Scoring

Scored for frameworks and engines, with **weight 0 for its first week**: the profile has its column, its ranking and its medals, but adds nothing to the composite yet. Its column header is marked **NEW**. See [weights](/docs/scoring/composite-score/#weights).
