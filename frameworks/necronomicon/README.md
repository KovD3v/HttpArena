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

TLS on 8081 is opened when `/certs/server.crt` is mounted. gzip is libdeflate's
level 1, through the framework's middleware.
