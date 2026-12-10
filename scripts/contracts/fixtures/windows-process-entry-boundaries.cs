using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Text.Json;
using System.Collections;

if (args.Length != 4 || Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(args[0]))) != args[1])
    throw new InvalidOperationException("ENTRY_BOUNDARY_COMPILER_IDENTITY");
var assembly = Assembly.LoadFrom(args[0]);
var app = assembly.GetType("Sollang.Compiler.Cli.CompilerApp", true)!;
var targetType = assembly.GetType("Sollang.Compiler.CompilationTarget", true)!;
var semanticType = assembly.GetType("Sollang.Compiler.Semantics.SemanticCompiler", true)!;
var generator = assembly.GetType("Sollang.Compiler.CodeGen.LlvmIrGenerator", true)!;
var rows = new List<object>();
foreach (var (name, kind, library) in new[] {
    ("windows", "WindowsX64", false), ("library", "WindowsX64", true),
    ("linux", "LinuxX64", false), ("browser", "Wasm32Browser", false) })
{
    var target = Enum.Parse(targetType, kind);
    var loaded = app.GetMethod("LoadProgram", BindingFlags.Static | BindingFlags.NonPublic)!
        .Invoke(null, [new[] { Path.GetFullPath(args[2]) }, null, target])!;
    var program = loaded.GetType().GetProperty("Program")!.GetValue(loaded)!;
    var semantic = Activator.CreateInstance(semanticType,
        BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic,
        null, [program, kind == "Wasm32Browser" ? 32 : 64], null)!;
    var bound = semanticType.GetMethod("Compile")!.Invoke(semantic, [null])!;
    if (((IEnumerable)bound.GetType().GetProperty("Warnings")!.GetValue(bound)!).Cast<object>().Any())
        throw new InvalidOperationException("ENTRY_BOUNDARY_WARNINGS");
    var writer = new StringWriter(System.Globalization.CultureInfo.InvariantCulture);
    generator.GetMethod("WriteProgram")!.Invoke(null, [bound, target, writer, library]);
    var llvm = writer.ToString();
    bool Has(string symbol) => Regex.IsMatch(llvm, @"^define[^\r\n]*@" + symbol + @"\(", RegexOptions.Multiline);
    if (Has("sollang_process_start") != (name == "windows")
        || (library && Has("sollang_start"))
        || (name is "linux" or "browser" && llvm.Contains("@ExitProcess(")))
        throw new InvalidOperationException("ENTRY_BOUNDARY_LEAK:" + name);
    File.WriteAllText(Path.Combine(args[3], name + ".ll"), llvm, new UTF8Encoding(false));
    rows.Add(new { id = name, passed = true });
}
Console.WriteLine(JsonSerializer.Serialize(new { status = "passed", completed = 4, total = 4, cases = rows }));
