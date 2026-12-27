// The scenarios of clients.py with System.Net.Quic, which is MsQuic on Windows.
//
// usage: peer ADDRESS PORT ROOT SCENARIO [NUMBER ...] [keep=MILLISECONDS]
//
// `keep` sends PING frames when nothing else was sent for this time.
// The program accepts only certificates for peer.test below the root, closes the connection with the code 7 and
// prints `ok` when everything was as expected.
#:property PublishAot=false
#:property InvariantGlobalization=true
#pragma warning disable CA1416, CA2252
using System.Net;
using System.Net.Quic;
using System.Net.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;

var numbers = args[4..].Where(word => !word.StartsWith("keep=")).Select(int.Parse).ToArray();
var keep = args[4..].Where(word => word.StartsWith("keep=")).Select(word => TimeSpan.FromMilliseconds(int.Parse(word[5..]))).ToArray();
var trust = new X509ChainPolicy { TrustMode = X509ChainTrustMode.CustomRootTrust, RevocationMode = X509RevocationMode.NoCheck };
trust.CustomTrustStore.Add(X509CertificateLoader.LoadCertificateFromFile(args[2]));
// Streams of the server beyond this number wait for the end of earlier ones.
await using var connection = await QuicConnection.ConnectAsync(new QuicClientConnectionOptions
{
    RemoteEndPoint = new IPEndPoint(IPAddress.Parse(args[0]), int.Parse(args[1])),
    DefaultStreamErrorCode = 0,
    DefaultCloseErrorCode = 0,
    MaxInboundUnidirectionalStreams = 10,
    HandshakeTimeout = TimeSpan.FromSeconds(60),
    KeepAliveInterval = keep.Length > 0 ? keep[0] : Timeout.InfiniteTimeSpan,
    ClientAuthenticationOptions = new SslClientAuthenticationOptions
    {
        ApplicationProtocols = [new SslApplicationProtocol("echo")], TargetHost = "peer.test", CertificateChainPolicy = trust,
    },
});
// MsQuic does not repeat a lost Finished message as long as it has new stream data to send, so the handshake is
// brought to its end with little data.
await Echo(100);
await (args[3] switch
{
    "echo" => Echo(100),
    "concurrent" => Concurrent(numbers[0], numbers[1]),
    "sequential" => Sequential(numbers[0]),
    "upload" => Upload(numbers[0]),
    "download" => Download(numbers[0]),
    "both" => Task.WhenAll(Upload(numbers[0]), Download(numbers[0])),
    "one_way" => OneWay(numbers[0], numbers[1]),
    "codes" => Codes(),
    "closed" => Closed(numbers[0]),
    "unread" => Unread(),
    "pause" => Pause(numbers[0]),
    _ => throw new ArgumentException(args[3]),
});
if (args[3] != "closed")
{
    await connection.CloseAsync(7);
}
Console.WriteLine("ok");

static void Check(bool good, string text)
{
    if (!good)
    {
        throw new InvalidOperationException(text);
    }
}

static byte[] Pattern(int size)
{
    var data = new byte[size];
    for (var at = 0; at < size; at++)
    {
        data[at] = (byte)(at * 7L + at / 251);
    }
    return data;
}

async Task<QuicStream> Open(string line, bool end = false)
{
    var stream = await connection.OpenOutboundStreamAsync(QuicStreamType.Bidirectional);
    await stream.WriteAsync(Encoding.ASCII.GetBytes(line), end);
    return stream;
}

static async Task<byte[]> ReadAll(QuicStream stream)
{
    using var output = new MemoryStream();
    await stream.CopyToAsync(output);
    return output.ToArray();
}

// Writes and reads at the same time, because the server answers before it has everything.
async Task<byte[]> Request(string line, byte[] data)
{
    await using var stream = await Open(line);
    var answer = ReadAll(stream);
    await stream.WriteAsync(data, true);
    return await answer;
}

async Task Echo(int size)
{
    var data = RandomNumberGenerator.GetBytes(size);
    Check((await Request("echo\n", data)).AsSpan().SequenceEqual(data), $"the echo of {size} octets");
}

async Task Concurrent(int count, int size)
{
    var streams = new List<QuicStream>();
    for (var at = 0; at < count; at++)
    {
        streams.Add(await Open("echo\n*"));
    }
    foreach (var stream in streams)
    {
        Check(await stream.ReadAsync(new byte[1]) == 1, "the first octet of a stream");
    }
    await Task.WhenAll(streams.Select(async stream =>
    {
        var data = RandomNumberGenerator.GetBytes(size);
        var answer = ReadAll(stream);
        await stream.WriteAsync(data, true);
        Check((await answer).AsSpan().SequenceEqual(data), "the echo on a concurrent stream");
        await stream.DisposeAsync();
    }));
}

async Task Sequential(int count)
{
    for (var at = 0; at < count; at++)
    {
        await Echo(at % 100 + 1);
    }
}

async Task Upload(int size)
{
    var data = RandomNumberGenerator.GetBytes(size);
    var answer = Encoding.ASCII.GetString(await Request("sink\n", data));
    Check(answer == $"{size} {Convert.ToHexStringLower(SHA256.HashData(data))}\n", $"the digest of {size} octets: {answer}");
}

async Task Download(int size) => Check((await Request($"send {size}\n", [])).AsSpan().SequenceEqual(Pattern(size)), $"{size} octets of the pattern");

async Task OneWay(int count, int size)
{
    await using var command = await Open($"open {count} {size}\n", true);
    var expected = Pattern(size);
    for (var at = 0; at < count; at++)
    {
        await using var stream = await connection.AcceptInboundStreamAsync();
        Check(stream.Type == QuicStreamType.Unidirectional && (await ReadAll(stream)).AsSpan().SequenceEqual(expected), $"stream {at} of the server");
    }
    Check(Encoding.ASCII.GetString(await ReadAll(command)) == $"opened {count}\n", "the answer to open");
    var data = RandomNumberGenerator.GetBytes(size);
    Console.WriteLine($"sent {size} {Convert.ToHexStringLower(SHA256.HashData(data))}");
    await using var own = await connection.OpenOutboundStreamAsync(QuicStreamType.Unidirectional);
    await own.WriteAsync(data, true);
    await own.WritesClosed;
}

static async Task<long?> StreamCode(Func<Task> action)
{
    try
    {
        await action();
        return null;
    }
    catch (QuicException error) when (error.QuicError == QuicError.StreamAborted)
    {
        return error.ApplicationErrorCode;
    }
}

// Resets and stops in both directions keep their codes.
async Task Codes()
{
    await using var reset = await Open("reset 1000 77\n");
    Check(await StreamCode(() => ReadAll(reset)) == 77, "the code of a reset of the server");
    await using var stopped = await Open("stop 55\n");
    Check(await StreamCode(() => stopped.WritesClosed) == 55, "the code of a stop of the server");
    Check(Encoding.ASCII.GetString(await ReadAll(stopped)) == "stopped\n", "the answer to stop");
    await using var given = await Open("echo\nsome octets");
    await given.ReadExactlyAsync(new byte[11]);
    given.Abort(QuicAbortDirection.Write, 99);
    Check(await StreamCode(() => ReadAll(given)) == 99, "the answer to a reset");
    await using var unwanted = await Open("send 100000000\n");
    await unwanted.ReadExactlyAsync(new byte[1000]);
    unwanted.Abort(QuicAbortDirection.Read, 1234);
    unwanted.CompleteWrites();
    await Echo(100);
}

async Task Closed(int code)
{
    await using var stream = await Open($"close {code}\n");
    try
    {
        await ReadAll(stream);
        Check(false, "the connection was not closed");
    }
    catch (QuicException error)
    {
        Check(error.QuicError == QuicError.ConnectionAborted && error.ApplicationErrorCode == code, $"the end was {error.QuicError} {error.ApplicationErrorCode}");
    }
}

// One stream whose answer is not read, one that the server does not read, and others that must not wait for them.
async Task Unread()
{
    await using var full = await Open("send 5000000\n", true);
    await using var held = await Open("hold\n");
    // MsQuic takes all of it into its own buffer and sends what the server permits.
    await held.WriteAsync(new byte[10_000_000]);
    for (var at = 0; at < 50; at++)
    {
        await Echo(1000);
    }
    await Task.WhenAll(Upload(3_000_000), Download(3_000_000));
    Check((await ReadAll(full)).AsSpan().SequenceEqual(Pattern(5_000_000)), "the answer that waited");
    held.Abort(QuicAbortDirection.Both, 1);
}

// Silence, then the connection must still work.
async Task Pause(int milliseconds)
{
    await Echo(100);
    await Task.Delay(milliseconds);
    await Echo(100);
}
