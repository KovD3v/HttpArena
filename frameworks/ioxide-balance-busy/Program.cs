using ioxide;
using IoxideBalance;

// Bench only: plaintext /baseline11 on ioxide with TcpOptions.AcceptBalance on in name only. Every reactor reads how
// busy it is at each tick, by the reading ACCEPT_BALANCE_READING names (CpuTime or BusyTime), and plans from the
// others' readings, but StartAfterMs lies past any run, so nothing is ever handed on: two entries that differ only in
// the reading differ only in what it costs.
LoadReading reading = Enum.Parse<LoadReading>(Environment.GetEnvironmentVariable("ACCEPT_BALANCE_READING") ?? "CpuTime");

var config = new ServerConfig
{
    ReactorCount   = Environment.ProcessorCount,
    RecvBufferSize = 16 * 1024,   // as the ioxide entry
    RecvSlots      = 256,
    Udp            = null,
    Quic           = null,
    Tcp = new TcpOptions
    {
        Port          = 8080,
        AcceptBalance = new AcceptBalanceOptions { StartAfterMs = int.MaxValue, Reading = reading },
    },
};

var threads = new Thread[config.ReactorCount];
for (int i = 0; i < threads.Length; i++)
{
    var reactor = new Reactor(i, config);
    reactor.TcpHandle = Http.ServeAsync;
    threads[i] = new Thread(reactor.Run) { Name = $"reactor-{i}" };
    threads[i].Start();
}

Console.WriteLine($"[ioxide-balance] {config.ReactorCount} reactors on :{config.Tcp.Port}, reading {reading}");
foreach (Thread thread in threads)
{
    thread.Join();
}
