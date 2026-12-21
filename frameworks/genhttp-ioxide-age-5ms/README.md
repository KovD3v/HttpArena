# genhttp-ioxide-age-5ms / genhttp-ioxide-age-10ms

Bench only, not for the board: does closing connections young, so that every session keeps coming
back on a new connection that accept balancing places afresh, help genhttp-ioxide's p99 under churn?

Both are [genhttp-ioxide-accept-on](../genhttp-ioxide-accept-on) (ioxide#797's accept balancing, at its
defaults) with MDA2AV/ioxide#798's keep-alive limit on top: `TcpOptions.MaxConnectionAgeMs`. A
request that arrives on a connection that age or older is its last: GenHTTP answers it with
`Connection: close`, and gcannon's session opens a new connection for its next request, as a browser
would. A session's first request comes right after its connect, so a connection carries one or two
requests, more when its pauses are short.

- `ioxide-798.patch`: #798's core, `src/ioxide` (head ea09356f), merged onto #797's head (367a8c29).
  #797 moved the accept's setup into `StartConnection`, where #798's age stamp (`AcceptedMs`) now goes.
  #798's HTTP/2 part is left out: it doesn't build on #799's pipes, and churn is HTTP/1.
- `genhttp-798.patch`: what ioxide#799 removed (`Rebalance` -> `AcceptBalance`, `RingHost` -> the
  connection's `Reactor`), plus `TcpTransportOptions.MaxConnectionAgeMs`, passed to ioxide, and the
  HTTP/1 driver counting each request (`TcpConnection.CountRequest()`) and answering the last with
  `Connection: close`.

They differ in one Dockerfile line, `MAX_CONNECTION_AGE_MS`: 5 or 10.

churn now requires connections to stay open (an idle timeout of 30 s or more, no `Connection: close`
or request limit sooner), so neither could be a board entry: this measures what the rule rules out.
A reconnect here is a loopback connect, without the round trips and TLS handshake of a real network.
