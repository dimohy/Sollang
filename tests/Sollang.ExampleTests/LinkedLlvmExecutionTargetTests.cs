using System.Text.Json;

internal static class LinkedLlvmExecutionTargetTests
{
    internal static int Run(string resultPath)
    {
        resultPath = Path.GetFullPath(resultPath);
        if (File.Exists(resultPath)) throw new IOException("Test result already exists.");
        var cases = new List<object>();
        const string windows = "target triple = \"x86_64-pc-windows-msvc\"\n";
        const string linux = "target triple = \"x86_64-unknown-linux-gnu\"\n";
        var failed = false;
        string? failure = null;
        void Check(string id, Action action)
        {
            action();
            cases.Add(new { id, status = "passed" });
        }
        void Require(bool value)
        {
            if (!value) throw new InvalidOperationException("Unexpected execution target.");
        }
        void Rejected(string llvm, string? mode, string code)
        {
            try { LinkedLlvmExecutionTarget.Resolve(llvm, mode); }
            catch (InvalidOperationException error) when (error.Message == code) { return; }
            throw new InvalidOperationException("Missing rejection: " + code);
        }
        try
        {
            Check("windows-native", () => Require(LinkedLlvmExecutionTarget.Resolve(windows, "windows") == TestTarget.WindowsX64));
            Check("linux-emission-on-windows-host", () => Require(LinkedLlvmExecutionTarget.Resolve(linux, "linux") == TestTarget.LinuxX64));
            Check("module-target-without-reusable-driver", () => Require(LinkedLlvmExecutionTarget.Resolve(linux) == TestTarget.LinuxX64));
            Check("declared-mode-mismatch", () => Rejected(linux, "windows", "LLVM_EXECUTION_TARGET_MISMATCH"));
            Check("missing-triple", () => Rejected("define i32 @main() { ret i32 0 }", null, "LLVM_EXECUTION_TRIPLE_INVALID"));
            Check("duplicate-triple", () => Rejected(windows + linux, null, "LLVM_EXECUTION_TRIPLE_INVALID"));
            Check("wasm-is-not-host-executable", () => Rejected("target triple = \"wasm32-unknown-unknown\"\n", null, "LLVM_EXECUTION_TARGET_UNSUPPORTED"));
            Check("unknown-mode-no-fallback", () => Rejected(windows, "unknown", "LLVM_EXECUTION_DECLARED_MODE_UNSUPPORTED"));
            Check("linux-original-execution-suffix", () =>
                Require(LinuxExpectation(resultPath, null, "linux\n") == "sample.stdout.llvm.linux.execute.txt"));
            Check("linux-architecture-execution-suffix", () =>
                Require(LinuxExpectation(resultPath, "linux\n", null) == "sample.stdout.llvm.linux-x64.execute.txt"));
            Check("linux-equivalent-expectations", () =>
                Require(LinuxExpectation(resultPath, "linux\r\n", "linux\n") == "sample.stdout.llvm.linux-x64.execute.txt"));
            Check("linux-conflicting-expectations", () =>
            {
                try { LinuxExpectation(resultPath, "one", "two"); }
                catch (InvalidOperationException error) when (error.Message == "LLVM_LINUX_EXECUTION_EXPECTATIONS_DISAGREE: sample")
                {
                    return;
                }
                throw new InvalidOperationException("Conflicting Linux expectations were accepted.");
            });
            Check("managed-policy-from-selected-dll", () =>
                Require(WindowsFixtureLink.PolicyAssembly("reference.dll", null) == "reference.dll"));
            Check("native-policy-from-runner", () =>
            {
                var policy = WindowsFixtureLink.PolicyAssembly("sollangc.exe", null);
                Require(policy == Path.Combine(AppContext.BaseDirectory, "Sollang.Compiler.dll"));
                Require(WindowsFixtureLink.Create(policy, AppContext.BaseDirectory, windows, []) is not null);
            });
            Check("separated-policy-from-verified-link", () =>
                Require(WindowsFixtureLink.PolicyAssembly("sollangc.exe", ["host", "link", "verified.dll"]) == "verified.dll"));
        }
        catch (Exception error)
        {
            failed = true;
            failure = error.ToString();
        }
        AtomicResultFile.Write(resultPath, JsonSerializer.Serialize(new
        {
            status = failed ? "failed" : "passed", completed = cases.Count, total = 15,
            cases, failure
        }, new JsonSerializerOptions { WriteIndented = true }));
        return failed ? 1 : 0;
    }

    private static string LinuxExpectation(string resultPath, string? current, string? original)
    {
        var directory = Directory.CreateDirectory(resultPath + "." + Guid.NewGuid().ToString("N"));
        try
        {
            var prefix = Path.Combine(directory.FullName, "sample.stdout.llvm.");
            if (current is not null) File.WriteAllText(prefix + "linux-x64.execute.txt", current);
            if (original is not null) File.WriteAllText(prefix + "linux.execute.txt", original);
            var selected = LinkedLlvmExecutionTarget.LinuxExpectation(directory.FullName, "sample");
            if (!File.Exists(selected)) throw new InvalidOperationException("Missing Linux expectation.");
            return Path.GetFileName(selected);
        }
        finally
        {
            directory.Delete(recursive: true);
        }
    }
}
