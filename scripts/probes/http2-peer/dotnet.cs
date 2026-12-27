#:sdk Microsoft.NET.Sdk.Web
#:property PublishAot=false
#:property UseAppHost=false
#:property InvariantGlobalization=true
// The .NET side of run.py: dotnet server|client <port> <folder>. Kestrel, or HttpClient. A server ends when its input ends.
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using Microsoft.AspNetCore.Server.Kestrel.Core;

var port = int.Parse(args[1]);
var folder = args[2];
if (args[0] == "server") {
    using var pem = X509Certificate2.CreateFromPemFile(Path.Combine(folder, "leaf.pem"), Path.Combine(folder, "key.pem"));
    var identity = X509CertificateLoader.LoadPkcs12(pem.Export(X509ContentType.Pfx), null);
    // The server watches its content root, which would be the whole repository.
    var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { ContentRootPath = AppContext.BaseDirectory });
    builder.Logging.ClearProviders();
    builder.WebHost.UseKestrelHttpsConfiguration().ConfigureKestrel(options => options.Listen(IPAddress.Loopback, port, listen => {
        listen.Protocols = HttpProtocols.Http2;
        listen.UseHttps(identity);
    }));
    var app = builder.Build();
    app.MapMethods("/bytes/{size:int}", ["GET", "HEAD"], async (int size, HttpContext context) => {
        context.Response.ContentLength = size;
        if (context.Request.Method == "GET") await context.Response.Body.WriteAsync(Pattern(size));
    });
    app.MapGet("/stream/{size:int}", async (int size, HttpContext context) => {
        await context.Response.Body.WriteAsync(Pattern(size));
        context.Response.AppendTrailer("x-result", "complete");
    });
    app.MapPost("/echo", async (HttpContext context) => await context.Request.Body.CopyToAsync(context.Response.Body));
    app.MapPost("/count", async (HttpContext context) => {
        var body = new MemoryStream();
        await context.Request.Body.CopyToAsync(body);
        return body.Length.ToString();
    });
    await app.StartAsync();
    Console.WriteLine("ready");
    await Console.In.ReadToEndAsync();
    await app.StopAsync();
    return;
}

var root = X509CertificateLoader.LoadCertificateFromFile(Path.Combine(folder, "root.pem"));
var handler = new SocketsHttpHandler {
    ConnectCallback = async (_, cancellation) => {
        var socket = new Socket(SocketType.Stream, ProtocolType.Tcp) { NoDelay = true };
        await socket.ConnectAsync(IPAddress.Loopback, port, cancellation);
        return new NetworkStream(socket, true);
    }
};
handler.SslOptions.RemoteCertificateValidationCallback = (_, certificate, _, _) => certificate!.Issuer == root.Subject;
using var client = new HttpClient(handler) {
    BaseAddress = new Uri($"https://peer.test:{port}"),
    DefaultRequestVersion = HttpVersion.Version20,
    DefaultVersionPolicy = HttpVersionPolicy.RequestVersionExact,
    Timeout = TimeSpan.FromSeconds(20)
};
var large = Pattern(3_000_000);
await Try("download", async () => Same(await client.GetByteArrayAsync("/bytes/3000000"), large));
// Not an echo: HttpClient reads a response only when it has sent the whole request.
await Try("upload", async () => Encoding.ASCII.GetString(await Post("/count", new ByteArrayContent(large))));
await Try("chunked", async () => Same(await Post("/echo", new StreamContent(new MemoryStream(Pattern(200_000)))), Pattern(200_000)));
await Try("trailers", async () => {
    using var response = await client.GetAsync("/stream/100000");
    return Same(await response.Content.ReadAsByteArrayAsync(), Pattern(100_000)) + " " + response.TrailingHeaders.GetValues("x-result").Single();
});
await Try("parallel", async () => {
    var all = await Task.WhenAll(Enumerable.Range(0, 300).Select(_ => client.GetByteArrayAsync("/bytes/1000")));
    return all.All(body => body.AsSpan().SequenceEqual(Pattern(1000))) + " " + all.Length;
});
await Try("cancelled", async () => {
    for (var index = 0; index < 20; index++) {
        using var source = new CancellationTokenSource(5);
        try { await client.GetAsync("/hold", source.Token); return "answered"; } catch (OperationCanceledException) { }
    }
    return Same(await client.GetByteArrayAsync("/bytes/9"), Pattern(9));
});

async Task<byte[]> Post(string target, HttpContent content) {
    using var response = await client.PostAsync(target, content);
    return await response.EnsureSuccessStatusCode().Content.ReadAsByteArrayAsync();
}

async Task Try(string label, Func<Task<string>> test) {
    try { Console.WriteLine($"{label} {await test()}"); } catch (Exception error) { Console.WriteLine($"{label} failed {error.Message} {error.InnerException?.Message}"); }
}

static string Same(byte[] left, byte[] right) => left.AsSpan().SequenceEqual(right).ToString();

static byte[] Pattern(int size) {
    var octets = new byte[size];
    for (var index = 0; index < size; index++) octets[index] = (byte)(index * 7 + index / 251);
    return octets;
}
