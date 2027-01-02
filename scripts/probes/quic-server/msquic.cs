#:property PublishAot=false
#:property UseAppHost=false
#:property NoWarn=CA1416;CA2252
// The server of README.md with System.Net.Quic, which is MsQuic. It proves the expectations of the cases
// a second time. .NET offers no options for Retry and key updates. It gives nobody the data of a closed
// connection, so `busy` would show nothing. It does not tell the version and names
// neither the code of a transport error nor the side that found it; run.py lists the cases that this affects.
// The certificate must be signed by the root itself: .NET would add an intermediate one to a store.
using System.Net;
using System.Net.Quic;
using System.Net.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;

var options = new Dictionary<string, long>
{
    ["port"] = 0, ["any"] = 0, ["seconds"] = 60, ["kind"] = 0, ["window"] = 1 << 20, ["streamwindow"] = 1 << 18,
    ["bidi"] = 100, ["uni"] = 100, ["idle"] = 30_000, ["update"] = 0, ["retry"] = 0, ["busy"] = 0, ["connections"] = 256,
};
foreach (var word in args)
{
    var parts = word.Split('=');
    if (parts.Length != 2 || !options.ContainsKey(parts[0]) || !long.TryParse(parts[1], out var value)) return Fail($"option {word}");
    options[parts[0]] = value;
}
if (options["kind"] + options["update"] + options["retry"] + options["busy"] != 0) return Fail("an option that .NET does not offer");

using var certificate = ReadIdentity();
var server = new Server(options, certificate);
await server.Run();
Say("done");
return 0;

static int Fail(string reason)
{
    Say($"failed {reason}");
    return 1;
}

static void Say(string line)
{
    lock (Console.Out)
    {
        Console.Out.Write(line + "\n");
        Console.Out.Flush();
    }
}

static X509Certificate2 ReadIdentity()
{
    var chain = File.ReadAllBytes("chain.bin");
    using var leaf = X509CertificateLoader.LoadCertificate(chain.AsSpan(4, BitConverter.ToInt32(chain, 0)));
    var parameters = leaf.GetECDsaPublicKey()!.ExportParameters(false);
    parameters.D = File.ReadAllBytes("key.bin");
    using var key = ECDsa.Create(parameters);
    using var both = leaf.CopyWithPrivateKey(key);
    // Windows signs only with a key in a container; this one is deleted when the certificate is disposed.
    return X509CertificateLoader.LoadPkcs12(both.Export(X509ContentType.Pfx), null);
}

sealed class Server(Dictionary<string, long> options, X509Certificate2 certificate)
{
    readonly CancellationTokenSource ended = new(TimeSpan.FromSeconds(options["seconds"]));
    readonly List<Task> connections = [];
    int count;

    static void Say(string line)
    {
        lock (Console.Out)
        {
            Console.Out.Write(line + "\n");
            Console.Out.Flush();
        }
    }

    public async Task Run()
    {
        var protocol = new SslApplicationProtocol("echo");
        var connectionOptions = new QuicServerConnectionOptions
        {
            DefaultStreamErrorCode = 1,
            DefaultCloseErrorCode = 0,
            IdleTimeout = TimeSpan.FromMilliseconds(options["idle"]),
            HandshakeTimeout = TimeSpan.FromSeconds(60),
            MaxInboundBidirectionalStreams = (int)options["bidi"],
            MaxInboundUnidirectionalStreams = (int)options["uni"],
            InitialReceiveWindowSizes = new QuicReceiveWindowSizes
            {
                Connection = (int)options["window"], LocallyInitiatedBidirectionalStream = (int)options["streamwindow"],
                RemotelyInitiatedBidirectionalStream = (int)options["streamwindow"], UnidirectionalStream = (int)options["streamwindow"],
            },
            ServerAuthenticationOptions = new SslServerAuthenticationOptions { ApplicationProtocols = [protocol], ServerCertificate = certificate },
        };
        await using var listener = await QuicListener.ListenAsync(new QuicListenerOptions
        {
            ListenEndPoint = new IPEndPoint(options["any"] == 1 ? IPAddress.Any : IPAddress.Loopback, (int)options["port"]),
            ApplicationProtocols = [protocol],
            ListenBacklog = 2000,
            ConnectionOptionsCallback = (_, _, _) => ValueTask.FromResult(connectionOptions),
        });
        Say($"listening {options["port"]}");
        while (!ended.IsCancellationRequested)
        {
            try
            {
                var connection = await listener.AcceptConnectionAsync(ended.Token);
                connections.Add(Serve(connection, ++count));
            }
            catch (Exception error) when (error is QuicException or System.Security.Authentication.AuthenticationException or OperationCanceledException)
            {
                // A handshake that failed, or the end.
            }
        }
        await Task.WhenAll(connections);
    }

    async Task Serve(QuicConnection connection, int number)
    {
        Say($"connected {number} 1");
        var closed = new TaskCompletionSource<long>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var end = ended.Token.Register(() => closed.TrySetResult(0));
        string cause;
        try
        {
            while (true)
            {
                var accept = connection.AcceptInboundStreamAsync().AsTask();
                if (await Task.WhenAny(accept, closed.Task) == closed.Task)
                {
                    await connection.CloseAsync(closed.Task.Result);
                    cause = $"local-application {closed.Task.Result}";
                    _ = accept.ContinueWith(task => task.Exception, TaskContinuationOptions.OnlyOnFaulted);
                    break;
                }
                _ = Answer(connection, await accept, number, closed);
            }
        }
        catch (QuicException error)
        {
            cause = error.QuicError switch
            {
                QuicError.ConnectionAborted => $"peer-application {error.ApplicationErrorCode}",
                QuicError.ConnectionIdle => "idle 0",
                _ => "transport unknown",
            };
        }
        await connection.DisposeAsync();
        Say($"closed {number} {cause}");
    }

    async Task Answer(QuicConnection connection, QuicStream stream, int number, TaskCompletionSource<long> closed)
    {
        await using var _ = stream;
        try
        {
            if (stream.Type == QuicStreamType.Unidirectional)
            {
                var (size, digest) = await Digest(stream, default);
                Say($"received {number} {size} {digest}");
                return;
            }
            var (line, rest) = await ReadLine(stream);
            var words = line?.Split(' ') ?? [];
            var values = words.Skip(1).Select(word => long.TryParse(word, out var value) && value >= 0 ? value : -1).ToArray();
            switch (words.FirstOrDefault(), values.Contains(-1) ? -1 : values.Length)
            {
                case ("echo", 0):
                    await stream.WriteAsync(rest);
                    await stream.CopyToAsync(stream, 65536);
                    stream.CompleteWrites();
                    break;
                case ("sink", 0):
                    var (size, digest) = await Digest(stream, rest);
                    await stream.WriteAsync(Encoding.ASCII.GetBytes($"{size} {digest}\n"), true);
                    break;
                case ("send", 1):
                    var drained = stream.CopyToAsync(Stream.Null);
                    await Pattern.Write(stream, values[0]);
                    stream.CompleteWrites();
                    await drained;
                    break;
                case ("hold", 0):
                    await closed.Task;
                    return;
                case ("reset", 2):
                    await Pattern.Write(stream, values[0]);
                    stream.Abort(QuicAbortDirection.Write, values[1]);
                    await stream.CopyToAsync(Stream.Null);
                    break;
                case ("stop", 1):
                    stream.Abort(QuicAbortDirection.Read, values[0]);
                    await stream.WriteAsync("stopped\n"u8.ToArray(), true);
                    break;
                case ("open", 2):
                    for (var at = 0L; at < values[0]; at++)
                    {
                        await using var pushed = await connection.OpenOutboundStreamAsync(QuicStreamType.Unidirectional);
                        await Pattern.Write(pushed, values[1]);
                        pushed.CompleteWrites();
                    }
                    await stream.WriteAsync(Encoding.ASCII.GetBytes($"opened {values[0]}\n"), true);
                    break;
                case ("close", 1):
                    closed.TrySetResult(values[0]);
                    // The stream must not end before the connection does.
                    await stream.WritesClosed;
                    return;
                case ("quit", 0):
                    ended.Cancel();
                    return;
                default:
                    stream.Abort(QuicAbortDirection.Both, 1);
                    return;
            }
            await stream.WritesClosed;
        }
        catch (QuicException error) when (error.QuicError == QuicError.StreamAborted)
        {
            stream.Abort(QuicAbortDirection.Both, error.ApplicationErrorCode!.Value);
        }
        catch (Exception error) when (error is QuicException or ObjectDisposedException or OperationCanceledException)
        {
            // The connection ended.
        }
    }

    /// The first line of a stream without its LF, and the octets that arrived with it.
    static async Task<(string?, byte[])> ReadLine(QuicStream stream)
    {
        var data = new byte[64];
        var size = 0;
        while (size < data.Length)
        {
            var count = await stream.ReadAsync(data.AsMemory(size));
            if (count == 0) return (null, []);
            var end = Array.IndexOf(data, (byte)'\n', size, count);
            size += count;
            if (end >= 0) return (Encoding.ASCII.GetString(data, 0, end), data[(end + 1)..size]);
        }
        return (null, []);
    }

    static async Task<(long, string)> Digest(QuicStream stream, byte[]? first)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var data = new byte[65536];
        var size = (long)(first?.Length ?? 0);
        hash.AppendData(first ?? []);
        for (int count; (count = await stream.ReadAsync(data)) > 0; size += count) hash.AppendData(data, 0, count);
        return (size, Convert.ToHexStringLower(hash.GetHashAndReset()));
    }
}

static class Pattern
{
    static readonly byte[] cycle = [.. Enumerable.Range(0, 251 * 256).Select(i => (byte)(i * 7 + i / 251))];

    public static async Task Write(Stream stream, long size)
    {
        for (; size > 0; size -= cycle.Length) await stream.WriteAsync(cycle.AsMemory(0, (int)Math.Min(size, cycle.Length)));
    }
}
