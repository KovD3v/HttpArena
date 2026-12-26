# limen-grpc

[Limen](https://limen-lang.org) is a small compiled language in which a program reaches files, the network
and the clock only through capabilities it was handed. This entry runs the gRPC server of its
standard library, `grpc.serve_raw`, on Limen's own HTTP/2, so it is typed `engine`. The protobuf codec is made
by the compiler from the fields of the two structs in `main.lmn`. TLS is OpenSSL's.

| Port | Listener | Profile |
| --- | --- | --- |
| 8080 | h2c | unary-grpc |
| 8443 | HTTP/2 over TLS | unary-grpc-tls |

Default configuration otherwise.
