#:sdk Microsoft.NET.Sdk.Web
#:property PublishAot=false
#:property UseAppHost=false
#:property NoWarn=CA1416;CA2252;CA2254
// The server of README.md with Kestrel on MsQuic. It proves the expectations of the cases a second time.
// Kestrel has no dynamic table for the client and no option for Retry; run.py lists the cases that this affects.
// The certificate must be signed by the root itself: .NET would add an intermediate one to a store.
using System.Collections.Concurrent;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using Microsoft.AspNetCore.Connections;
using Microsoft.AspNetCore.Connections.Features;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.AspNetCore.Server.Kestrel.Core;
using BadHttpRequestException = Microsoft.AspNetCore.Http.BadHttpRequestException;

const long NoError = 0x100, InternalError = 0x102;
var options = new Dictionary<string, long>
{
    ["port"] = 0, ["any"] = 0, ["seconds"] = 60, ["kind"] = 0, ["window"] = 1 << 20, ["streamwindow"] = 1 << 18, ["bidi"] = 100,
    ["idle"] = 30_000, ["retry"] = 0, ["fields"] = 16_384, ["drain"] = 10_000,
};
foreach (var word in args)
{
    var parts = word.Split('=');
    if (parts.Length != 2 || !options.ContainsKey(parts[0]) || !long.TryParse(parts[1], out var value)) return Fail($"option {word}");
    options[parts[0]] = value;
}
if (options["kind"] + options["retry"] != 0) return Fail("an option that Kestrel does not offer");

var connections = new ConcurrentDictionary<MultiplexedConnectionContext, bool>();
var ended = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
using var certificate = ReadIdentity();
// The server watches its content root, which would be the whole repository.
var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { ContentRootPath = AppContext.BaseDirectory });
builder.Logging.ClearProviders();
builder.Services.Configure<HostOptions>(host => host.ShutdownTimeout = TimeSpan.FromMilliseconds(options["drain"]));
builder.WebHost.UseQuic(quic => quic.MaxBidirectionalStreamCount = (int)options["bidi"]).ConfigureKestrel(kestrel =>
{
    kestrel.AddServerHeader = false;
    kestrel.Limits.MaxRequestBodySize = null;
    kestrel.Limits.MinRequestBodyDataRate = null;
    kestrel.Limits.MinResponseDataRate = null;
    kestrel.Limits.MaxRequestHeaderCount = 1000;
    kestrel.Limits.MaxRequestHeadersTotalSize = (int)options["fields"];
    kestrel.Limits.Http3.MaxRequestHeaderFieldSize = (int)options["fields"];
    kestrel.Limits.KeepAliveTimeout = TimeSpan.FromMilliseconds(options["idle"]);
    kestrel.RequestHeaderEncodingSelector = _ => Encoding.Latin1;
    kestrel.Listen(options["any"] == 1 ? IPAddress.Any : IPAddress.Loopback, (int)options["port"], listen =>
    {
        listen.Protocols = HttpProtocols.Http3;
        listen.UseHttps(certificate);
        ((IMultiplexedConnectionBuilder)listen).Use(next => async connection =>
        {
            connections[connection] = true;
            await next(connection);
            connections.TryRemove(connection, out _);
        });
    });
});
await using var app = builder.Build();
app.Run(Serve);
await app.StartAsync();
Say($"listening {options["port"]}");
await Task.WhenAny(ended.Task, Task.Delay(TimeSpan.FromSeconds(options["seconds"])));
if (ended.Task.IsCompleted && ended.Task.Result == "close")
{
    foreach (var connection in connections.Keys)
    {
        connection.Features.GetRequiredFeature<IProtocolErrorCodeFeature>().Error = NoError;
        connection.Abort(new ConnectionAbortedException());
    }
}
else
{
    Say("shutdown");
    // Kestrel uses up its whole time limit when a request ends in the moment in which it stops.
    await Task.Delay(200);
}
await app.StopAsync();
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

static byte[] Pattern(long size, long from = 0)
{
    var data = new byte[size];
    for (var at = 0; at < size; at++)
    {
        data[at] = (byte)((from + at) * 7 + (from + at) / 251);
    }
    return data;
}

// Every request has its own task, so none waits for another one.
async Task Serve(HttpContext context)
{
    var path = context.Request.Path.Value ?? "";
    try
    {
        await Route(context, path.StartsWith('/') ? path[1..].Split('/') : [""]);
    }
    catch (Exception error) when (error is OperationCanceledException or IOException and not BadHttpRequestException)
    {
        var code = context.Features.Get<IProtocolErrorCodeFeature>()?.Error ?? -1;
        if (code >= 0) Say($"cancelled {path} {code}");
    }
}

async Task Route(HttpContext context, string[] words)
{
    var values = words[1..].Select(word => word.Length > 0 && word.All(char.IsAsciiDigit) ? long.Parse(word) : -1).ToArray();
    var post = words[0] is "echo" or "sha256" or "early" or "unread";
    var count = words[0] switch
    {
        "bytes" or "pieces" or "unsized" or "gzip" or "abort" or "status" => 1,
        "slow" => 2,
        "headers" or "shutdown" or "close" or "echo" or "sha256" or "early" or "unread" => 0,
        _ => -1,
    };
    var method = context.Request.Method;
    if (count != values.Length || values.Contains(-1))
    {
        await Answer(context, 404, "404\n"u8.ToArray());
    }
    else if (post ? method != "POST" : method is not ("GET" or "HEAD"))
    {
        context.Response.Headers.Allow = post ? "POST" : "GET";
        await Answer(context, 405, "405\n"u8.ToArray());
    }
    else
    {
        await Act(context, words[0], values);
    }
}

Task Act(HttpContext context, string name, long[] values) => name switch
{
    "bytes" => Answer(context, 200, Pattern(values[0]), Octets),
    "pieces" => Pieces(context, values[0], 10_000, true, 0),
    "unsized" => Pieces(context, values[0], 10_000, false, 0),
    "slow" => Pieces(context, values[0] * 100, 100, false, values[1]),
    "gzip" => Gzip(context, values[0]),
    "abort" => Abort(context, values[0]),
    "status" => Answer(context, (int)values[0], Encoding.ASCII.GetBytes($"{values[0]}\n")),
    "headers" => Fields(context),
    "echo" => Echo(context),
    "sha256" => Digest(context),
    "early" => Early(context),
    "unread" => Answer(context, 200, "unread\n"u8.ToArray()),
    "shutdown" => Shutdown(context),
    _ => Close(context),
};

static async Task Answer(HttpContext context, int status, byte[] content, string type = "text/plain")
{
    context.Response.StatusCode = status;
    context.Response.ContentType = type;
    if (status is not (204 or 304))
    {
        context.Response.ContentLength = content.Length;
        await context.Response.Body.WriteAsync(content, context.RequestAborted);
    }
}

static async Task Pieces(HttpContext context, long size, int step, bool counted, long pause)
{
    context.Response.ContentType = Octets;
    context.Response.ContentLength = counted ? size : null;
    // Without this, Kestrel would add content-length to a response without content.
    await context.Response.StartAsync(context.RequestAborted);
    for (var at = 0L; at < size; at += step)
    {
        if (at > 0 && pause > 0) await Task.Delay((int)pause, context.RequestAborted);
        await context.Response.Body.WriteAsync(Pattern(Math.Min(step, size - at), at), context.RequestAborted);
        await context.Response.Body.FlushAsync(context.RequestAborted);
    }
}

static async Task Gzip(HttpContext context, long size)
{
    if (!context.Request.Headers.AcceptEncoding.ToString().Contains("gzip"))
    {
        await Answer(context, 406, "406\n"u8.ToArray());
        return;
    }
    using var output = new MemoryStream();
    using (var gzip = new GZipStream(output, CompressionLevel.Optimal, true)) gzip.Write(Pattern(size));
    context.Response.Headers.ContentEncoding = "gzip";
    context.Response.Headers.Vary = "accept-encoding";
    await Answer(context, 200, output.ToArray(), Octets);
}

static async Task Abort(HttpContext context, long size)
{
    context.Response.ContentType = Octets;
    await context.Response.Body.WriteAsync(Pattern(size));
    await context.Response.Body.FlushAsync();
    // The octets should have a chance to arrive before the reset.
    await Task.Delay(100);
    context.Features.Get<IHttpResetFeature>()!.Reset((int)InternalError);
}

static Task Fields(HttpContext context)
{
    var request = context.Request;
    var text = new StringBuilder($"{request.Method} {request.Scheme} {request.Host} {request.Path}\n");
    foreach (var (name, values) in request.Headers)
    {
        // Kestrel adds the authority as Host.
        foreach (var value in name == "Host" ? [] : values.ToArray()) text.Append($"{name.ToLowerInvariant()}: {value}\n");
    }
    return Answer(context, 200, Encoding.Latin1.GetBytes(text.ToString()));
}

static async Task Echo(HttpContext context)
{
    context.Response.ContentType = Octets;
    await context.Response.StartAsync(context.RequestAborted);
    var buffer = new byte[65536];
    int count;
    while ((count = await context.Request.Body.ReadAsync(buffer, context.RequestAborted)) > 0)
    {
        await context.Response.Body.WriteAsync(buffer.AsMemory(0, count), context.RequestAborted);
        await context.Response.Body.FlushAsync(context.RequestAborted);
    }
}

static async Task Digest(HttpContext context)
{
    using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
    var (buffer, total, count) = (new byte[65536], 0L, 0);
    while ((count = await context.Request.Body.ReadAsync(buffer, context.RequestAborted)) > 0)
    {
        hash.AppendData(buffer, 0, count);
        total += count;
    }
    await Answer(context, 200, Encoding.ASCII.GetBytes($"{total} {Convert.ToHexStringLower(hash.GetHashAndReset())}\n"));
}

static async Task Early(HttpContext context)
{
    await Answer(context, 200, "early\n"u8.ToArray());
    await context.Response.CompleteAsync();
    await context.Request.Body.CopyToAsync(Stream.Null, context.RequestAborted);
}

async Task Shutdown(HttpContext context)
{
    await Answer(context, 200, "shutdown\n"u8.ToArray());
    await context.Response.CompleteAsync();
    ended.TrySetResult("shutdown");
}

async Task Close(HttpContext context)
{
    ended.TrySetResult("close");
    await Task.Delay(Timeout.Infinite, context.RequestAborted);
}

partial class Program
{
    const string Octets = "application/octet-stream";
}
