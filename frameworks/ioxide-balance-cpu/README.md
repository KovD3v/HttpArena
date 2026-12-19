# ioxide-balance-cpu / ioxide-balance-busy

Bench only, not for the board: what it costs a reactor to measure how busy it is, for ioxide's accept balancing
(`TcpOptions.AcceptBalance`, MDA2AV/ioxide#797).

Both entries serve plaintext `/baseline11` on ioxide's raw recv/send API, with `AcceptBalance` on and its
`StartAfterMs` past any run: every reactor reads itself at each tick and plans from the others' readings, but
nothing is ever handed on. They differ in one line, `ACCEPT_BALANCE_READING` in the Dockerfile:

- `ioxide-balance-cpu`: `LoadReading.CpuTime`, the default. The thread's CPU time, one syscall a tick, nothing in the loop.
- `ioxide-balance-busy`: `LoadReading.BusyTime`. The larger of the time on a CPU or waiting for one and the time out of
  the loop's wait for completions: two vDSO clock reads around each wait, and a second syscall a tick.

ioxide comes from `packages/`, built from #797 at 367a8c29 (only `lib/net11.0/ioxide.dll` kept), as no release has
`AcceptBalanceOptions.Reading` yet. The HTTP/1.1 handling is the ioxide entry's, cut down to `/baseline11`.
