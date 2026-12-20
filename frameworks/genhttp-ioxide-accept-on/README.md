# genhttp-ioxide-accept-on / genhttp-ioxide-accept-off

Bench only, not for the board: does ioxide's accept balancing (`TcpOptions.AcceptBalance`,
MDA2AV/ioxide#797) help genhttp-ioxide under churn?

Both are [genhttp-ioxide](../genhttp-ioxide) on ioxide built from #797 at 367a8c29, as no release
has the option yet. The Dockerfile packs ioxide's packages from that commit under their own version,
`0.37.765-accept.367a8c29`, and builds GenHTTP at genhttp-ioxide's commit against them.
`genhttp-accept-balance.patch` covers what ioxide#799 removed: the engine passes `AcceptBalance` in place of
`Rebalance`, and takes a connection's `Reactor` in place of `RingHost`, as connections no longer move.

They differ in one Dockerfile line, `ACCEPT_BALANCE`:

- `genhttp-ioxide-accept-on`: `AcceptBalance = new AcceptBalanceOptions()`, the defaults. A
  reactor that reads busy hands the sockets it accepts to lighter ones.
- `genhttp-ioxide-accept-off`: `AcceptBalance = null`. Each socket stays where the kernel's
  `SO_REUSEPORT` hash put it.

The log has one `[accept-balance]` line at start, then one every 30 s while sockets are being
handed on: how many so far, and how many reactors handed any.
