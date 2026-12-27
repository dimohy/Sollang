// The scenarios of clients.py with HttpClient over HTTP/3, which is MsQuic on Windows.
//
// usage: peer ADDRESS PORT ROOT SCENARIO [NUMBER ...]
//
// Every request must use HTTP/3. The program accepts only certificates for peer.test below the root and prints
// `ok` when everything was as expected.
#:property PublishAot=false
#:property InvariantGlobalization=true
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;

const long InternalError = 0x102;
var numbers = args[4..].Select(int.Parse).ToArray();
var trust = new X509ChainPolicy { TrustMode = X509ChainTrustMode.CustomRootTrust, RevocationMode = X509RevocationMode.NoCheck };
trust.CustomTrustStore.Add(X509CertificateLoader.LoadCertificateFromFile(args[2]));
using var client = await Connect();
await (args[3] switch
{
    "requests" => Requests(),
    "sequential" => Sequential(client, numbers[0]),
    "concurrent" => Concurrent(numbers[0], numbers[1]),
    "both" => Both(client, numbers[0]),
    "stalled" => Stalled(numbers[0]),
    "cancelled" => Cancelled(),
    "shutdown" => Shutdown(),
    _ => throw new ArgumentException(args[3]),
});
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

static byte[] Digest(byte[] data) => Encoding.ASCII.GetBytes($"{data.Length} {Convert.ToHexStringLower(SHA256.HashData(data))}\n");

// A client has one connection to a server.
async Task<HttpClient> Connect()
{
    var handler = new SocketsHttpHandler
    {
        UseProxy = false, UseCookies = false, AllowAutoRedirect = false, Expect100ContinueTimeout = TimeSpan.FromSeconds(60),
        SslOptions = { CertificateChainPolicy = trust },
    };
    var client = new HttpClient(handler)
    {
        BaseAddress = new Uri($"https://{args[0]}:{args[1]}"), Timeout = TimeSpan.FromSeconds(90),
        DefaultRequestVersion = HttpVersion.Version30, DefaultVersionPolicy = HttpVersionPolicy.RequestVersionExact,
    };
    // This name also becomes the one that the certificate must have.
    client.DefaultRequestHeaders.Host = $"peer.test:{args[1]}";
    // MsQuic does not repeat a lost Finished message as long as it has new stream data to send, so the handshake is
    // brought to its end with a small request.
    await Expect(client, "/bytes/10", Pattern(10));
    return client;
}

// A message does not take the version from the defaults of the client.
static HttpRequestMessage Request(string path, HttpMethod? method = null, HttpContent? content = null) =>
    new(method ?? HttpMethod.Get, path) { Version = HttpVersion.Version30, VersionPolicy = HttpVersionPolicy.RequestVersionExact, Content = content };

static async Task<HttpResponseMessage> Expect(HttpClient client, string path, byte[] content, HttpMethod? method = null, HttpContent? sent = null, int status = 200)
{
    using var request = Request(path, method, sent);
    var response = await client.SendAsync(request);
    var found = await response.Content.ReadAsByteArrayAsync();
    Check(response.Version == HttpVersion.Version30, $"{path} came with HTTP/{response.Version}");
    Check((int)response.StatusCode == status && found.AsSpan().SequenceEqual(content), $"{request.Method} {path} gave {(int)response.StatusCode} with {found.Length} octets");
    return response;
}

static Task Post(HttpClient client, string path, byte[] data, byte[] content) => Expect(client, path, content, HttpMethod.Post, new ByteArrayContent(data));

// Every request of README.md.
async Task Requests()
{
    foreach (var size in (int[])[0, 1, 10_000, 100_001])
    {
        foreach (var kind in (string[])["bytes", "pieces", "unsized"])
        {
            var length = (await Expect(client, $"/{kind}/{size}", Pattern(size))).Content.Headers.NonValidated.Contains("content-length");
            Check(length == (kind != "unsized"), $"content-length for /{kind}/{size}");
        }
        var data = RandomNumberGenerator.GetBytes(size);
        await Post(client, "/echo", data, data);
        await Post(client, "/sha256", data, Digest(data));
        await Post(client, "/early", data, "early\n"u8.ToArray());
        await Post(client, "/unread", data, "unread\n"u8.ToArray());
    }
    await Expect(client, "/slow/5/20", Pattern(500));
    foreach (var status in (int[])[204, 304, 404, 418, 503])
    {
        await Expect(client, $"/status/{status}", status is 204 or 304 ? [] : Encoding.ASCII.GetBytes($"{status}\n"), status: status);
    }
    var head = await Expect(client, "/bytes/5000", [], HttpMethod.Head);
    Check(head.Content.Headers.ContentLength == 5000, "content-length for HEAD");
    await Expect(client, "/nothing", "404\n"u8.ToArray(), status: 404);
    await Expect(client, "/echo", "405\n"u8.ToArray(), status: 405);
    await Headers();
    await Continue();
    await Coded();
    await Aborted();
}

async Task Headers()
{
    using var request = Request("/headers");
    request.Headers.Add("x-first", "1");
    request.Headers.UserAgent.Add(new ProductInfoHeaderValue("peer", "1"));
    var lines = (await (await client.SendAsync(request)).Content.ReadAsStringAsync()).Split('\n');
    Check(lines[0] == $"GET https peer.test:{args[1]} /headers" && lines[1..^1].Order().SequenceEqual(["user-agent: peer/1", "x-first: 1"]), $"/headers gave {string.Join(" | ", lines)}");
}

// Without the interim response this would take until the time limit of the client.
async Task Continue()
{
    var data = RandomNumberGenerator.GetBytes(5000);
    using var request = Request("/sha256", HttpMethod.Post, new ByteArrayContent(data));
    request.Headers.ExpectContinue = true;
    using var response = await client.SendAsync(request);
    Check((await response.Content.ReadAsByteArrayAsync()).AsSpan().SequenceEqual(Digest(data)), "the request with 100-continue");
}

async Task Coded()
{
    using var request = Request("/gzip/50000");
    request.Headers.AcceptEncoding.Add(new StringWithQualityHeaderValue("gzip"));
    using var response = await client.SendAsync(request);
    using var content = new System.IO.Compression.GZipStream(await response.Content.ReadAsStreamAsync(), System.IO.Compression.CompressionMode.Decompress);
    using var output = new MemoryStream();
    await content.CopyToAsync(output);
    Check(response.Content.Headers.ContentEncoding.Single() == "gzip" && output.ToArray().AsSpan().SequenceEqual(Pattern(50_000)), "the coded response");
}

async Task Aborted()
{
    try
    {
        await client.GetByteArrayAsync("/abort/1000");
        Check(false, "the aborted response came to an end");
    }
    catch (Exception error) when (error is HttpRequestException or HttpProtocolException)
    {
        var cause = error as HttpProtocolException ?? error.InnerException as HttpProtocolException;
        Check(cause?.ErrorCode == InternalError, $"the aborted response: {error}");
    }
}

static async Task Sequential(HttpClient client, int count)
{
    for (var at = 0; at < count; at++)
    {
        await Expect(client, $"/bytes/{at}", Pattern(at));
    }
}

// All requests are open before the first one ends.
async Task Concurrent(int count, int size)
{
    var uploads = Enumerable.Range(0, count).Select(_ => new Upload(RandomNumberGenerator.GetBytes(size + 10), 10)).ToArray();
    var answers = uploads.Select(async upload =>
    {
        using var request = Request("/echo", HttpMethod.Post, upload);
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
        var content = await response.Content.ReadAsStreamAsync();
        var found = new byte[upload.Data.Length];
        await content.ReadExactlyAsync(found, 0, 10);
        upload.Answered.SetResult();
        await content.ReadExactlyAsync(found, 10, size);
        Check(await content.ReadAsync(new byte[1]) == 0 && found.AsSpan().SequenceEqual(upload.Data), "the echo of a concurrent request");
    }).ToArray();
    await Task.WhenAny(Task.WhenAll(uploads.Select(upload => upload.Answered.Task)), Task.WhenAll(answers));
    foreach (var upload in uploads)
    {
        upload.Rest.SetResult();
    }
    await Task.WhenAll(answers);
}

// Transfers in both directions at the same time.
static async Task Both(HttpClient client, int size)
{
    var data = RandomNumberGenerator.GetBytes(size);
    await Task.WhenAll(Post(client, "/sha256", data, Digest(data)), Expect(client, $"/bytes/{size}", Pattern(size)));
}

// An upload that stops in the middle delays neither its own connection nor another one.
async Task Stalled(int size)
{
    using var other = await Connect();
    using var upload = new Upload(RandomNumberGenerator.GetBytes(size), size / 2);
    var stalled = Expect(client, "/sha256", Digest(upload.Data), HttpMethod.Post, upload);
    await upload.Begun.Task;
    foreach (var each in (HttpClient[])[other, client])
    {
        await Sequential(each, 20);
        await Both(each, 200_000);
    }
    Check(!stalled.IsCompleted, "the upload did not wait");
    upload.Rest.SetResult();
    await stalled;
}

// Requests that are given up while the server answers and while it reads.
async Task Cancelled()
{
    using (var response = await client.GetAsync("/slow/1001/20", HttpCompletionOption.ResponseHeadersRead))
    {
        await (await response.Content.ReadAsStreamAsync()).ReadExactlyAsync(new byte[100]);
    }
    using var upload = new Upload(new byte[100_000], 50_000);
    using var end = new CancellationTokenSource();
    var given = client.PostAsync("/sha256", upload, end.Token);
    await upload.Begun.Task;
    await Expect(client, "/bytes/10", Pattern(10));
    await end.CancelAsync();
    try
    {
        await given;
        Check(false, "the cancelled request came to an end");
    }
    catch (OperationCanceledException)
    {
    }
    await Both(client, 100_000);
}

// A response that is open when the server begins its shutdown arrives completely, then the connection ends.
async Task Shutdown()
{
    using var other = await Connect();
    using var response = await client.GetAsync("/slow/20/50", HttpCompletionOption.ResponseHeadersRead);
    var content = await response.Content.ReadAsStreamAsync();
    var found = new byte[2000];
    await content.ReadExactlyAsync(found, 0, 100);
    await Expect(other, "/shutdown", "shutdown\n"u8.ToArray());
    await content.ReadExactlyAsync(found, 100, 1900);
    Check(await content.ReadAsync(new byte[1]) == 0 && found.AsSpan().SequenceEqual(Pattern(2000)), "the slow response");
}

// Content that is sent up to a position and the rest of it when `Rest` is set.
sealed class Upload(byte[] data, int first) : HttpContent
{
    public byte[] Data => data;
    public TaskCompletionSource Begun { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public TaskCompletionSource Answered { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
    public TaskCompletionSource Rest { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

    protected override Task SerializeToStreamAsync(Stream stream, TransportContext? context) => SerializeToStreamAsync(stream, context, default);

    protected override async Task SerializeToStreamAsync(Stream stream, TransportContext? context, CancellationToken end)
    {
        await stream.WriteAsync(data.AsMemory(0, first), end);
        await stream.FlushAsync(end);
        Begun.TrySetResult();
        await Rest.Task.WaitAsync(end);
        await stream.WriteAsync(data.AsMemory(first), end);
    }

    protected override bool TryComputeLength(out long length)
    {
        length = data.Length;
        return true;
    }
}
