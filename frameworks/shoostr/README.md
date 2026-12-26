# shoostr

[Shoostr](https://github.com/SuppieRK/Shoostr) 2026.12.25.1 on Jetty 12.1 and Java 25.

## Listeners

One Shoostr application per port, all of them registering the same endpoints:

| Port | Protocol | Options |
|------|----------|---------|
| 8080 | HTTP/1.1, WebSocket | defaults |
| 8081 | HTTP/1.1 over TLS | `tls(...)` |
| 8082 | cleartext HTTP/2, with HTTP/1.1 fallback | `setHttp2(true)` |
| 8443 | HTTP/2 over TLS, with HTTP/1.1 fallback | `setHttp2(true)`, `tls(...)` |

## Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/baseline11` | GET, POST | Sums `a`, `b` and, on POST, the body |
| `/baseline2` | GET | Sums `a` and `b` |
| `/delay/{ms}` | GET | Waits, then answers with the delay |
| `/json/{count}?m=N` | GET | First `count` dataset items with `total = price * quantity * m` |
| `/json?k=N` | POST | Reorders every array of the posted document |
| `/echo` | POST | Returns the body |
| `/static/{name}` | GET, HEAD | Files from `/data/static`, pre-compressed where the client accepts it |
| `/ws` | GET | WebSocket echo |

## Notes

- JSON goes through Shoostr's `Codec` interface, implemented with Jackson as in its
  [JSON guide](https://suppierk.github.io/Shoostr/json/codec/). `POST /json` binds the body to
  Jackson's `JsonNode`.
- Handlers run on Jetty's platform threads, Shoostr's default. `/delay/{ms}` is the exception: it
  blocks, so its route has a virtual-thread
  [endpoint executor](https://suppierk.github.io/Shoostr/lifecycle/executors/).
- `/static/{name}` reads from disk on every request through `response.file(...)`, and sends the `.br`
  or `.gz` file next to the original when the client accepts it. Shoostr's `staticFiles` mount does
  not look for those files, so the handler picks one from `Accept-Encoding`.
- WebSockets use the managed API, which assembles messages and controls demand.

## Settings other than the defaults

- `setCompression(true)`: the documented gzip option, at its default level.
- `setMaxResponseBytes(2 MiB)`, from 1 MiB: `POST /json` accepts documents of up to 1 MiB, and the
  same numbers can take a few more characters in the answer.

There are no JVM flags, and thread pools, selectors, socket options and HTTP/2 limits are untouched.
