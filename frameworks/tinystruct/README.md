# tinystruct

[tinystruct](https://github.com/tinystruct/tinystruct) served by its Netty module,
[tinystruct-netty-http-server](https://github.com/tinystruct/tinystruct-netty-http-server), on the native
epoll transport.

The endpoints are `@Action` methods in `httparena.Benchmark`; the framework injects the `Request` and
`Response`. `default.url_rewrite=enabled` in `application.properties` turns on clean URLs, so `/baseline11`
routes the same way as `/?q=baseline11`. Static files are served by the Netty module's own static file
handler, not by an action.

| Endpoint | Port | Profile |
|---|---|---|
| `GET/POST /baseline11` | `8080` | baseline, limited-conn, latency-1m, latency-10k, connections-1m, uneven-con |
| `GET /delay/{ms}` | `8080` | async |
| `POST /json?k=N` | `8080` | json |
| `GET /json/{count}?m=N` | `8080` | json-comp |
| `GET /json/{count}?m=N` | `8081` (TLS) | json-tls |
| `POST /echo` | `8081` (TLS) | 8gbit |
| `GET /static/{name}` | `8081` (TLS) | static-tls |
| `GET /baseline2` | `8443` (h2, TLS) | baseline-h2 |
| `GET /static/{name}` | `8443` (h2, TLS) | static-h2 |
| `GET /baseline2` | `8082` (h2c) | baseline-h2c |
| `GET /json/{count}?m=N` | `8082` (h2c) | json-h2c |

`entrypoint.sh` starts a single JVM serving plaintext HTTP/1.1 on port `8080` and HTTP/2 cleartext on
port `8082` (`--h2c-port 8082`: prior knowledge, `Upgrade: h2c`, or plain HTTP/1.1). When
`/certs/server.crt` and `/certs/server.key` are mounted it also serves HTTP/1.1 over TLS on port `8081`
(`--ssl-port 8081`, no ALPN) and HTTP/2 over TLS on port `8443` (`--h2-port 8443`, ALPN `h2` or
`http/1.1`). Every HTTP/2 stream runs through the same handlers as an HTTP/1.1 request.

- `delay` schedules its reply on the channel's Netty event loop (`ResponseBuilder.executor()`) and returns
  a `CompletableFuture`, so no thread waits while the timer runs.
- `json` (`GET /json/{count}?m=N`) returns the plain JSON string. The Netty module's response compression
  (`server.compression.enabled=true`, level 6) encodes it with br or gzip when the request's
  `Accept-Encoding` allows it.
- `jsonPost` (`POST /json?k=N`) parses the body with `Builder`/`Builders.parseStrict(text, 64)`, which
  rejects anything that is not RFC 8259 JSON, reorders every array in place (reverse, then rotate right
  by `k mod n`), and serializes it back.
- `echo` reads the body through `Request.stream()` and returns it as a `ByteBuffer`, which the Netty
  module wraps into the response without copying.
- `/static/*` is served by `HttpStaticFileHandler` (`server.static.dir=/data/static`,
  `server.static.prefix=/static`): files are read from disk on every request, and a pre-compressed `.gz`
  or `.br` twin is served when `Accept-Encoding` allows it (`server.static.precompressed=gzip,br`, gzip
  preferred), with the original `Content-Type`, `Content-Encoding` and `Vary: Accept-Encoding`. A missing
  file falls through to the router, which answers 404.

These need tinystruct 1.8.3 (`parseStrict`, `ByteBuffer` results; `setSharedInstance(true)` is from 1.8.2) and
`tinystruct-netty-http-server` 1.1.19 (HTTP/2 listeners, `server.static.prefix` and pre-compressed
static files) or later. `Benchmark` calls `setSharedInstance(true)`, so every request runs on the one
application instance instead of a per-session clone.

Profiles not subscribed:
- `async-db`, `fortunes`: tinystruct's built-in DB layer is synchronous JDBC and there is no PostgreSQL database service in this benchmark profile for sync-only pooling without R2DBC/async drivers.
- `spec`, H3, WebSocket and gRPC: not supported by the Netty module (`HttpRequestHandler` short-circuits
  `OPTIONS` for CORS, and there are no QUIC, WebSocket or gRPC listeners).

The server is started the way tinystruct's `bin/dispatcher` starts it:

```
java -cp target/classes:lib/* org.tinystruct.system.Dispatcher start \
     --import org.tinystruct.system.NettyHttpServer --import httparena.Benchmark \
     --server-port 8080 --h2c-port 8082
```
