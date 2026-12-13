using System.Text.Json;

internal static class RawLlvmFixtureTests
{
    internal static int Run(string resultPath)
    {
        if (File.Exists(resultPath)) throw new IOException("Test result already exists.");
        var cases = new List<object>();
        string? failure = null;
        var source = "import sollang.compiler.llvm.text as llvm\nmain { [\n\"\"\"\nmain { }\n\"\"\"; ~ ] => sources!\nsources! -> llvm.emit\n}";
        void Check(string id, string text, bool expected)
        {
            if (RawLlvmFixture.SupportsCanonicalProviderEmission(text) != expected)
                throw new InvalidOperationException("Unexpected raw LLVM fixture classification: " + id);
            cases.Add(new { id, status = "passed" });
        }
        try
        {
            foreach (var name in new[] { "1123-selfhost-materialized-console-call", "613-selfhost-com-runtime", "662-selfhost-parallel-source-context" })
            {
                var rootPath = Path.Combine("examples", "regression", "expected", name + ".root.txt");
                if (!File.Exists(rootPath)) throw new InvalidOperationException("Explicit canonical root missing.");
                Check(name, File.ReadAllText(Path.Combine("examples", "regression", name + ".slg")), true);
            }
            Check("mutable-wrapper", source, true);
            Check("immutable-wrapper", source.Replace("sources!", "sources"), true);
            Check("linux-wrapper", source.Replace("llvm.emit", "llvm.emitLinux"), true);
            Check("wasm-wrapper", source.Replace("llvm.emit", "llvm.emitWasm"), true);
            Check("alias-wrapper", source.Replace("as llvm", "as backend").Replace("llvm.emit", "backend.emit"), true);
            Check("extra-effect-is-not-reusable", source.Replace("sources! ->", "7 -> println\nsources! ->"), false);
            Check("dynamic-input-is-not-reusable", source.Replace("=> sources!", "=> other!"), false);
            Check("extra-import-is-not-reusable", "import example.extra as extra\n" + source, false);
            Check("different-api-is-not-reusable", source.Replace("llvm.emit", "llvm.inspect"), false);
            Check("root-only-is-not-raw", "import sollang.compiler.llvm.text as llvm\nmain { sources -> llvm.emit }", false);
            Check("comment-is-not-source", "# " + source.Replace("\n", "\n# "), false);
            var tree = Path.GetFullPath("examples/regression/fixtures/429-selfhost-root");
            var paths = RawLlvmFixture.RootSources(tree).Select(path => Path.GetRelativePath(tree, path));
            if (!paths.SequenceEqual(["Alpha.slg", "Zeta.slg", Path.Combine("nested", "Beta.slg")]))
                throw new InvalidOperationException("Unexpected user root reference files");
            cases.Add(new { id = "reference-user-root", status = "passed" });
            CheckProducerCoverage(cases);
        }
        catch (Exception error) { failure = error.ToString(); }
        AtomicResultFile.Write(resultPath, JsonSerializer.Serialize(new
        {
            status = failure is null ? "passed" : "failed", completed = cases.Count, total = 24,
            cases, failure
        }, new JsonSerializerOptions { WriteIndented = true }));
        return failure is null ? 0 : 1;
    }

    private static void CheckProducerCoverage(List<object> cases)
    {
        var managedHash = new string('A', 64);
        var nativeHash = new string('B', 64);
        var otherHash = new string('C', 64);
        static JsonElement Run(string compiler, string hash) => JsonSerializer.SerializeToElement(new
        {
            compiler, compilerSha256 = hash, inputHashes = new Dictionary<string, string> { [compiler] = hash }
        });
        static JsonElement Case(string path, string hash, string role, bool driver)
        {
            string[] command = driver ? [path, "windows-stdlib", "stdlib"] :
                path.EndsWith(".dll", StringComparison.Ordinal) ? ["dotnet", path, "build"] : [path, "build"];
            var commandInputHashes = new Dictionary<string, string> { [path] = hash };
            return JsonSerializer.SerializeToElement(new
            {
                id = "fixture", requiresSelfHostCompiler = driver, oracle = new { kind = role == "emit" ? "llvm" : "runtime" },
                processes = new[] { new { command, commandInputHashes, role } }
            });
        }
        var managed = Run("compiler.dll", managedHash);
        var native = Run("compiler.exe", nativeHash);
        var coverage = new CompilerComparisonCoverage();
        void Check(string id, JsonElement left, JsonElement right, string expected)
        {
            coverage.Observe(managed, native, left, right);
            if (coverage.Summary() != expected) throw new InvalidOperationException(id + ": " + coverage.Summary());
            cases.Add(new { id, status = "passed" });
        }
        void Reject(string id, JsonElement left, JsonElement right, string reason)
        {
            try { coverage.Observe(managed, native, left, right); }
            catch (InvalidOperationException error) when (error.Message.StartsWith(reason, StringComparison.Ordinal))
            {
                cases.Add(new { id, status = "passed" });
                return;
            }
            throw new InvalidOperationException("Expected rejection: " + id);
        }
        var a = Case("compiler.dll", managedHash, "compile", false);
        var b = Case("compiler.exe", nativeHash, "compile", false);
        var emit = Case("driver.exe", nativeHash, "emit", true);
        Check("independent-compile", a, b, "PASS actual managed/native results 1/1");
        Check("same-driver-different-path", emit, Case("alias.exe", nativeHash, "emit", true),
            "PASS regression results 2/2; direct managed/native=1; shared selfhost driver=1; distinct selfhost drivers=0");
        Check("distinct-driver-runtime", Case("driver.exe", otherHash, "run", true), Case("driver.exe", nativeHash, "run", true),
            "PASS regression results 3/3; direct managed/native=1; shared selfhost driver=1; distinct selfhost drivers=1");
        Reject("asymmetric-route", a, emit, "Compiler routes differ");
        Reject("native-in-both-runs", b, b, "Missing compiler invocation");
        Reject("wrong-compiler", Case("other.dll", managedHash, "compile", false), b, "Compiler invocation differs");
        Reject("wrong-command-hash", a, Case("compiler.exe", otherHash, "compile", false), "Compiler invocation differs");
        Reject("missing-compile", Case("test.exe", nativeHash, "run", false), b, "Missing compile process");
        Reject("changed-driver", emit, Case("compiler.exe", otherHash, "emit", true), "Ambiguous or changed selfhost driver");
    }
}
