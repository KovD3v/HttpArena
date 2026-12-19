# Necronomicon

[Necronomicon](https://github.com/MDA2AV/Necronomicon) is an HTTP/1.1 server framework
in COBOL (GnuCOBOL 3.2): a worker process per CPU, each with its own `SO_REUSEPORT`
listener and epoll loop; a one-pass HTTP/1.1 parser; routes whose `{path}` and
`?query` parameters are bound before the handler runs; handlers that answer later;
gzip middleware; TLS through OpenSSL. Every system call is CALLed from COBOL.

This entry is the application only. `app.cob` registers the routes and has one
handler per endpoint; the Dockerfile builds the framework from its repository at a
pinned commit.

| Endpoint | Handler |
|---|---|
| `GET`, `POST /baseline11?a&b` | the sum of `a`, `b` and the body's number |
| `GET /delay/{ms}` | `nec-sleep` for `ms`, then `ms` |
| `POST /echo` (TLS on 8081) | the body as it came |
| `GET /json/{count}?m` | the dataset's first `count` items with their totals, written by the framework's JSON writer |
| `POST /json?k` | the body parsed into a JSON document, every array reversed and turned right by `k`, written back |

`/data/dataset.json` is parsed once, before the workers start, into the framework's
JSON document model, and each item gets a `total` member. A request sets the totals
of the items it answers with - price times quantity times `m`, a `COMPUTE` - and has
the framework's writer write an object whose `items` array is a slice of the
dataset's own array: the node holds the first slot and a count, as every array in a
document does. Nothing is kept serialized between requests; every byte of the body
is written from the document's values on the request it answers.

Two things the document model does that a reviewer may want to know:

- A string or key carries a flag, set when it enters the document (by the parser or
  the builders), saying it has nothing to escape; the writer then copies its bytes
  in one move instead of looking at each one. It is how every document behaves, not
  something this entry sets.
- Reals are held as exact decimals (digits and a power of ten), COBOL's own kind of
  number, and written back from those.

TLS on 8081 is opened when `/certs/server.crt` is mounted. gzip is libdeflate's
level 1, through the framework's middleware.
