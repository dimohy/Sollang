using System.Text.Json;

// A reusable wrapper invokes a selfhost driver instead of the run's selected
// compiler. Its snapshot still matters, but the same driver can serve both runs.
internal sealed class CompilerComparisonCoverage
{
    private int direct;
    private int sharedDriver;
    private int distinctDrivers;

    internal void Observe(JsonElement managed, JsonElement native, JsonElement left, JsonElement right)
    {
        var a = Producer(managed, left);
        var b = Producer(native, right);
        if (a.Driver != b.Driver)
            throw new InvalidOperationException($"Compiler routes differ: {left.GetProperty("id").GetString()}");
        if (!a.Driver)
        {
            if (a.Hash == b.Hash)
                throw new InvalidOperationException("Comparison requires distinct managed and native compilers");
            direct++;
        }
        else if (a.Hash == b.Hash)
            sharedDriver++;
        else
            distinctDrivers++;
    }

    private static (bool Driver, string Hash) Producer(JsonElement run, JsonElement test)
    {
        var driver = test.GetProperty("requiresSelfHostCompiler").GetBoolean();
        var id = test.GetProperty("id").GetString();
        var role = !driver ? "compile" :
            test.GetProperty("oracle").GetProperty("kind").GetString() == "llvm" ? "emit" : "run";
        var compiler = run.GetProperty("compiler").GetString()!;
        var index = !driver && Path.GetExtension(compiler).Equals(".dll", StringComparison.OrdinalIgnoreCase) ? 1 : 0;
        string? hash = null;
        foreach (var process in test.GetProperty("processes").EnumerateArray())
        {
            var actualRole = process.GetProperty("role").GetString();
            if (driver && actualRole == "compile")
                throw new InvalidOperationException($"Unexpected direct compilation for selfhost fixture: {id}");
            if (actualRole != role) continue;
            var command = process.GetProperty("command");
            if (command.GetArrayLength() <= index || index == 1 && command[0].GetString() != "dotnet")
                throw new InvalidOperationException($"Missing compiler invocation: {id}");
            var path = command[index].GetString();
            if (string.IsNullOrEmpty(path) || !process.GetProperty("commandInputHashes").TryGetProperty(path, out var pin)
                || pin.GetString() is not { Length: 64 } digest || !digest.All(char.IsAsciiHexDigit))
                throw new InvalidOperationException($"Missing compiler command hash: {id}");
            if (driver)
            {
                if (hash is not null || command.GetArrayLength() < 2
                    || (run.GetProperty("inputHashes").TryGetProperty(path, out var pinned) && pinned.GetString() != digest))
                    throw new InvalidOperationException($"Ambiguous or changed selfhost driver: {id}");
            }
            else if (path != compiler || run.GetProperty("compilerSha256").GetString() != digest
                || run.GetProperty("inputHashes").GetProperty(compiler).GetString() != digest)
                throw new InvalidOperationException($"Compiler invocation differs from selected product: {id}");
            hash = digest;
        }
        return (driver, hash ?? throw new InvalidOperationException($"Missing {role} process: {id}"));
    }

    internal string Summary()
    {
        var total = direct + sharedDriver + distinctDrivers;
        return total == direct
            ? $"PASS actual managed/native results {direct}/{total}"
            : $"PASS regression results {total}/{total}; direct managed/native={direct}; shared selfhost driver={sharedDriver}; distinct selfhost drivers={distinctDrivers}";
    }
}
