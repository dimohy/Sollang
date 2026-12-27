#:sdk Microsoft.NET.Sdk.Web
#:property PublishAot=false
#:property UseAppHost=false
#:property NoWarn=CA1416;CA2252;CA2254
// Kestrel on MsQuic with one path, /echo, which sends the content of a request and its trailers back. The command
// line and the files are those of ../http3-server/README.md.
using System.Net;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using Microsoft.AspNetCore.Server.Kestrel.Core;

var options = new Dictionary<string, int> { ["port"] = 0, ["seconds"] = 60, ["kind"] = 0 };
foreach (var word in args)
{
    var parts = word.Split('=');
    options[parts[0]] = int.Parse(parts[1]);
}
var chain = File.ReadAllBytes("chain.bin");
using var leaf = X509CertificateLoader.LoadCertificate(chain.AsSpan(4, BitConverter.ToInt32(chain, 0)));
var parameters = leaf.GetECDsaPublicKey()!.ExportParameters(false);
parameters.D = File.ReadAllBytes("key.bin");
using var key = ECDsa.Create(parameters);
using var both = leaf.CopyWithPrivateKey(key);
// Windows signs only with a key in a container; this one is deleted when the certificate is disposed.
using var certificate = X509CertificateLoader.LoadPkcs12(both.Export(X509ContentType.Pfx), null);

// The server watches its content root, which would be the whole repository.
var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { ContentRootPath = AppContext.BaseDirectory });
builder.Logging.ClearProviders();
builder.WebHost.UseQuic().ConfigureKestrel(kestrel => kestrel.Listen(IPAddress.Loopback, options["port"], listen =>
{
    listen.Protocols = HttpProtocols.Http3;
    listen.UseHttps(certificate);
}));
await using var app = builder.Build();
app.Run(async context =>
{
    context.Response.ContentType = "application/octet-stream";
    await context.Request.Body.CopyToAsync(context.Response.Body);
    foreach (var (name, value) in context.Request.GetTrailers()) context.Response.AppendTrailer(name, value);
});
await app.StartAsync();
Console.Out.Write($"listening {options["port"]}\n");
Console.Out.Flush();
await Task.Delay(TimeSpan.FromSeconds(options["seconds"]));

static class Extensions
{
    public static IHeaderDictionary GetTrailers(this HttpRequest request) =>
        request.CheckTrailersAvailable() ? request.HttpContext.Features.Get<Microsoft.AspNetCore.Http.Features.IHttpRequestTrailersFeature>()!.Trailers : new HeaderDictionary();
}
