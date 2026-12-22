# genhttp-ioxide-accept-two

Bench only, not for the board: genhttp-ioxide-accept-on with another rule for which reactor gets a new
connection.

It is the same build as [genhttp-ioxide-accept-on](../genhttp-ioxide-accept-on) and -accept-off, ioxide at
367a8c29 (MDA2AV/ioxide#797), but for `ioxide-accept-two.patch`, which replaces #797's readings, averages and
options with one number a reactor and one comparison an accept, and two limits:

- As each pass of its loop begins, a reactor writes down how far behind it is: how long its last pass took, and
  0.1 ms for each completion it just found ready. The others add how long it has been in its present pass.
- The reactor that accepts a socket looks at one other, each in turn, and hands the socket over if that one is
  at least 2 ms less behind.
- What a connection asks for shows in no number while it is new, nor once it is quiet, not used for three seconds. So a
  reactor is handed only few within three seconds, up to a sixteenth of its connections that are not quiet and eight
  more, and none while it has an eighth and eight more quiet ones than the reactors have on average, if as many of
  them were handed to it.
- On each tick, every 250 ms, a reactor goes over a quarter of its connections, 1,024 at least, to enforce the
  timeouts and to count the quiet ones. ioxide goes over all of them each time, which holds up whatever comes in
  meanwhile: with a million connections that shows at p99.9. This part is a trial here.

`TcpOptions.AcceptBalance` is a bool here, which `genhttp-accept-balance.patch` passes on. `ACCEPT_BALANCE=0` in
the Dockerfile turns it off, which leaves what genhttp-ioxide-accept-off runs.

The log has one `[accept-balance]` line at start, then one every 30 s while sockets are being handed on: how
many so far, and how many reactors handed any.
