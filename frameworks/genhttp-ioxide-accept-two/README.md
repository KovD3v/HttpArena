# genhttp-ioxide-accept-two

Bench only, not for the board: genhttp-ioxide-accept-on with another rule for which reactor gets a new
connection.

It is the same build as [genhttp-ioxide-accept-on](../genhttp-ioxide-accept-on) and -accept-off, ioxide at
367a8c29 (MDA2AV/ioxide#797), but for `ioxide-accept-two.patch`, which replaces #797's readings, averages and
options with one number a reactor and one comparison an accept:

- As each pass of its loop begins, a reactor writes down how far behind it is: how long its last pass took, and
  0.1 ms for each completion it just found ready. The others add how long it has been in its present pass.
- The reactor that accepts a socket looks at one other, each in turn, and hands the socket over if that one is
  at least 2 ms less behind.
- A reactor is handed one only while few of those it was handed came in the last three seconds, or have been quiet for
  as long: fewer than a sixteenth of all it has open, and four more. What such a connection will ask for shows in no
  number yet.

`TcpOptions.AcceptBalance` is a bool here, which `genhttp-accept-balance.patch` passes on. `ACCEPT_BALANCE=0` in
the Dockerfile turns it off, which leaves what genhttp-ioxide-accept-off runs.

The log has one `[accept-balance]` line at start, then one every 30 s while sockets are being handed on: how
many so far, and how many reactors handed any.
