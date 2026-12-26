# limen

[Limen](https://limen-lang.org) is a small compiled language in which a program reaches files, the network
and the clock only through capabilities it was handed. This entry runs the HTTP/1.1 server of its
standard library, `http.serve_raw`, which is written in Limen itself, so it is typed `engine`. TLS is
OpenSSL's.

| Port | Listener | Profiles |
| --- | --- | --- |
| 8080 | HTTP/1.1 | baseline, limited-conn, json, latency-1m, latency-10k, async, connections-1m, 8gbit |
| 8081 | HTTP/1.1 over TLS | json-tls, 8gbit |

`limen-h2` (HTTP/2 and HTTP/3), `limen-grpc` and `limen-ws` are the rest of the entry.

- One worker thread per CPU of the container. Each has a queue of tasks and an epoll set of its own, and
  every connection is a task.
- `http.serve_raw` hands the handler the request as the bytes that came, and it reads the parts it needs
  out of them. Each request is parsed from its own bytes, and answers to requests that arrive together go
  out in one write.
- `/data/dataset.json` is read and decoded at start; every JSON answer is computed and encoded for its
  request.
- Default configuration otherwise: `http.server` with the time limits it has out of the box.
