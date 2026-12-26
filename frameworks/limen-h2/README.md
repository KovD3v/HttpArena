# limen-h2

[Limen](https://limen-lang.org) is a small compiled language in which a program reaches files, the network
and the clock only through capabilities it was handed. This entry runs the HTTP/2 and HTTP/3
servers of its standard library, `http2.serve_raw` and `http3.serve_raw`. HPACK, QPACK, flow control and
QUIC are written in Limen, so it is typed `engine`. The TLS handshakes are OpenSSL's.

| Port | Listener | Profiles |
| --- | --- | --- |
| 8443 | HTTP/2 over TLS | baseline-h2, static-h2 |
| 8443/udp | HTTP/3 | baseline-h3, static-h3 |
| 8082 | HTTP/2 in clear text, prior knowledge | baseline-h2c |

- Header blocks are decoded for every request, against HTTP/2's own dynamic table.
- Static files come from `/data/static`, or their `.br` beside them when the client takes that, through
  `fs.cached` of the standard library. Requests fill that cache, nothing is read ahead at start, and each
  read compares the file on disk with the one it kept, so a replaced file is in the next answer.
- Default configuration otherwise.
