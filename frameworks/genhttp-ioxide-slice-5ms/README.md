# genhttp-ioxide-slice-5ms / genhttp-ioxide-slice-10ms

Bench only, not for the board: does ioxide's pass slice (`ServerConfig.PassSliceMs`, MDA2AV/ioxide#795)
lower genhttp-ioxide's GET p99 under churn?

A reactor's pass runs every completion its ring has ready, handlers inline, and the sends they queue
reach the kernel only at the next `io_uring_enter`, when the pass is over. A GET answered just before a
10 ms `/spin` in the same pass waits for that spin. With a slice, a pass that outlives it hands the
kernel what it queued before it goes on, between two completions, never part way through one: a
response then waits about the slice and the handler running when it ran out.

Both are [genhttp-ioxide-accept-on](../genhttp-ioxide-accept-on) (ioxide from #797, accept balancing on,
an idle connection kept 30 s) with #795 on top:

- `ioxide-795.patch` is #795 (`src/ioxide`, head c5c95bf2) merged onto #797's head (367a8c29) by hand.
  #799 removed the rebalancer, whose tick #795 also ran within a pass; here a slice only hands the
  kernel the pass's sends.
- `genhttp-795.patch` is genhttp-accept-balance.patch plus `ReactorOptions.PassSliceMs`, which the
  engine passes to ioxide's `ServerConfig`.

They differ in one Dockerfile line, `PASS_SLICE_MS`: 5 or 10. The log's first line names it.
