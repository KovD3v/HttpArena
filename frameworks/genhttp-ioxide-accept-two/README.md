# genhttp-ioxide-accept-two

Bench only, not for the board: genhttp-ioxide-accept-on with another rule for which reactor gets a new
connection.

It is the same build as [genhttp-ioxide-accept-on](../genhttp-ioxide-accept-on) and -accept-off, ioxide at
367a8c29 (MDA2AV/ioxide#797), but for `ioxide-accept-two.patch`, which replaces #797's readings, averages and
options with one number a reactor and one comparison an accept:

- Once a pass of its loop, each reactor writes down how far behind it is: the completions it just found ready,
  plus ten for each millisecond its passes lately ran, or that it has been in its present one.
- The reactor that accepts a socket looks at one other, each in turn, and hands the socket over if that one,
  with it, is at most half as far behind.
- A reactor is handed no more sockets than it accepts itself, with two at most saved up.

`TcpOptions.AcceptBalance` is a bool here, which `genhttp-accept-balance.patch` passes on. `ACCEPT_BALANCE=0` in
the Dockerfile turns it off, which leaves what genhttp-ioxide-accept-off runs.

The log has one `[accept-balance]` line at start, then one every 30 s while sockets are being handed on: how
many so far, and how many reactors handed any.
