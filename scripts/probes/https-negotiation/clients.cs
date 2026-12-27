#:property PublishAot=false
#:property UseAppHost=false
#:property InvariantGlobalization=true
// The .NET side of run.py: dotnet clients.dll <port> <folder>. HttpClient with four version policies. Prints the version
// of the response, what the server says about it, and whether an echo and 20 requests at the same time were right.
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography.X509Certificates;

var port = int.Parse(args[0]);
var root = X509CertificateLoader.LoadCertificateFromFile(Path.Combine(args[1], "root.pem"));
foreach (var (label, version, policy) in new[] {
    ("1.1 exact", HttpVersion.Version11, HttpVersionPolicy.RequestVersionExact),
    ("1.1 or higher", HttpVersion.Version11, HttpVersionPolicy.RequestVersionOrHigher),
    ("2.0 exact", HttpVersion.Version20, HttpVersionPolicy.RequestVersionExact),
    ("2.0 or lower", HttpVersion.Version20, HttpVersionPolicy.RequestVersionOrLower),
}) {
    var handler = new SocketsHttpHandler {
        MaxConnectionsPerServer = 4,
        ConnectCallback = async (_, cancellation) => {
            var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
            await socket.ConnectAsync(IPAddress.Loopback, port, cancellation);
            return new NetworkStream(socket, true);
        }
    };
    handler.SslOptions.RemoteCertificateValidationCallback = (_, certificate, _, _) => certificate!.Issuer == root.Subject;
    using var client = new HttpClient(handler) {
        BaseAddress = new Uri($"https://peer.test:{port}"), DefaultRequestVersion = version, DefaultVersionPolicy = policy, Timeout = TimeSpan.FromSeconds(30)
    };
    try {
        using var first = await client.GetAsync("/version");
        var name = await first.Content.ReadAsStringAsync();
        var content = Pattern(200_000);
        using var second = await client.PostAsync("/echo", new ByteArrayContent(content));
        var echoed = Same(await second.Content.ReadAsByteArrayAsync(), content);
        var many = await Task.WhenAll(Enumerable.Range(1000, 20).Select(size => client.GetByteArrayAsync($"/bytes/{size}")));
        Console.WriteLine($"{label}: {first.Version} {name} {echoed} {many.All(body => body.Length >= 1000 && Same(body, Pattern(body.Length)))}");
    } catch (Exception error) {
        Console.WriteLine($"{label}: {error.Message} {error.InnerException?.Message}");
    }
}

static bool Same(byte[] left, byte[] right) => left.AsSpan().SequenceEqual(right);

static byte[] Pattern(int size) {
    var octets = new byte[size];
    for (var index = 0; index < size; index++) octets[index] = (byte)(index * 7 + index / 251);
    return octets;
}
