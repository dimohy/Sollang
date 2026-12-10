using System.Text;
using System.Text.RegularExpressions;

internal static class LlvmAssertions
{
    internal static bool IsManagedProducer(string compilerPath) =>
        Path.GetExtension(compilerPath).Equals(".dll", StringComparison.OrdinalIgnoreCase)
        || (File.Exists(Path.ChangeExtension(compilerPath, ".dll"))
            && File.Exists(Path.ChangeExtension(compilerPath, ".runtimeconfig.json")));

    internal static (string Contains, string NotContains, string RegexCounts) SelectPaths(
        string expectedDirectory, string name, string target, bool managedProducer)
    {
        string PathFor(string suffix, string? family = null) => Path.Combine(expectedDirectory,
            name + (family is null ? "" : "." + family) + suffix);
        string Select(string suffix, string? family = null)
        {
            var targetPath = PathFor("." + target + suffix, family);
            return target == "linux-x64" && File.Exists(targetPath) ? targetPath : PathFor(suffix, family);
        }
        string[] families = managedProducer ? ["csharp"] : ["slg", "selfhost"];
        foreach (var family in families)
        {
            var producerPaths = (Contains: Select(".llvm.contains.txt", family),
                NotContains: Select(".llvm.not-contains.txt", family),
                RegexCounts: Select(".llvm.regex-counts.txt", family));
            string[] paths = [producerPaths.Contains, producerPaths.NotContains, producerPaths.RegexCounts];
            if (!paths.Any(File.Exists))
                continue;
            if (!paths.SelectMany(ReadAssertions).Any())
                throw new InvalidDataException("Producer-specific LLVM assertions must not be empty.");
            return producerPaths;
        }
        return SelectCommonPaths(expectedDirectory, name, target);
    }

    internal static (string Contains, string NotContains, string RegexCounts) SelectCommonPaths(
        string expectedDirectory, string name, string target)
    {
        string Select(string suffix)
        {
            var targetPath = Path.Combine(expectedDirectory, name + "." + target + suffix);
            return target == "linux-x64" && File.Exists(targetPath)
                ? targetPath : Path.Combine(expectedDirectory, name + suffix);
        }
        return (Select(".llvm.contains.txt"), Select(".llvm.not-contains.txt"),
            Select(".llvm.regex-counts.txt"));
    }

    internal static bool Verify(
        string llvmPath,
        string containsPath,
        string notContainsPath,
        string regexCountsPath,
        out string error)
    {
        if (!File.Exists(llvmPath))
        {
            error = $"LLVM file not found: {llvmPath}";
            return false;
        }

        var raw = File.ReadAllText(llvmPath, Encoding.UTF8);
        var llvm = NormalizeCollectionControlNames(NormalizeHeapAllocationNames(NormalizeLlvmTypeIdentities(raw)));
        var rawContains = UsesRawSelfhostAssertions(containsPath);
        var rawNotContains = UsesRawSelfhostAssertions(notContainsPath);
        foreach (var expected in ReadAssertions(containsPath))
        {
            var normalExpected = rawContains ? expected : NormalizeLlvmTypeIdentities(expected);
            if (!(rawContains ? raw : llvm).Contains(normalExpected, StringComparison.Ordinal))
            {
                error = $"LLVM does not contain '{expected}'";
                return false;
            }
        }

        foreach (var forbidden in ReadAssertions(notContainsPath))
        {
            var normalForbidden = rawNotContains ? forbidden : NormalizeLlvmTypeIdentities(forbidden);
            if ((rawNotContains ? raw : llvm).Contains(normalForbidden, StringComparison.Ordinal))
            {
                error = $"LLVM unexpectedly contains '{forbidden}'";
                return false;
            }
        }

        // This additional contract is shared by both producers, even when a
        // producer-specific legacy contract is selected above.
        var sharedPath = SharedRegexCountsPath(regexCountsPath);
        var sharedAssertions = sharedPath is null ? Array.Empty<string>() : ReadAssertions(sharedPath).ToArray();
        if (sharedPath is not null && File.Exists(sharedPath) && sharedAssertions.Length == 0)
        {
            error = "Shared LLVM regex-count assertions must not be empty.";
            return false;
        }
        var primaryLlvm = UsesRawSelfhostAssertions(regexCountsPath) ? raw : llvm;
        var primary = ReadAssertions(regexCountsPath).Select(rule => (Rule: rule, Llvm: primaryLlvm));
        var shared = sharedAssertions.Select(rule => (Rule: rule, Llvm: llvm));
        foreach (var (assertion, candidate) in primary.Concat(shared))
        {
            var separator = assertion.IndexOf('\t');
            if (separator <= 0
                || !int.TryParse(assertion[..separator], out var expectedCount)
                || expectedCount < 0)
            {
                error = $"invalid LLVM regex-count assertion '{assertion}'; expected '<count><TAB><regex>'";
                return false;
            }
            var pattern = assertion[(separator + 1)..];
            var actualCount = Regex.Matches(
                candidate,
                pattern,
                RegexOptions.CultureInvariant).Count;
            if (actualCount != expectedCount)
            {
                error = $"LLVM regex '{pattern}' matched {actualCount} time(s), expected {expectedCount}";
                return false;
            }
        }

        error = "";
        return true;
    }

    private static bool UsesRawSelfhostAssertions(string path)
    {
        var name = Path.GetFileName(path);
        return name.Contains(".selfhost.llvm.", StringComparison.Ordinal)
            || name.Contains(".selfhost.linux-x64.llvm.", StringComparison.Ordinal);
    }

    internal static string? SharedRegexCountsPath(string regexCountsPath)
    {
        var name = Path.GetFileName(regexCountsPath);
        var shared = Regex.Replace(name,
            @"(?:\.(?:csharp|slg|selfhost))?(?:\.linux-x64)?\.llvm\.regex-counts\.txt$",
            ".common.llvm.regex-counts.txt", RegexOptions.CultureInvariant);
        return shared == name ? null : Path.Combine(Path.GetDirectoryName(regexCountsPath)!, shared);
    }

    // Local SSA spelling is producer-specific. Rename only actual allocation
    // definitions and their exact uses, separately in each function. The size,
    // stored type, pointer relationship, alignment and count remain assertions.
    static string NormalizeHeapAllocationNames(string value) =>
        Regex.Replace(value, @"(?ms)^define[^\r\n]+\{.*?^\}", static function =>
        {
            var body = function.Value;
            var occupied = Regex.Matches(body, @"%heap\d+(?![-A-Za-z0-9_.$])")
                .Select(match => match.Value).ToHashSet(StringComparer.Ordinal);
            var names = new Dictionary<string, string>(StringComparer.Ordinal);
            var ordinal = 0;
            foreach (Match allocation in Regex.Matches(body,
                @"(?m)^\s*(%v\d+) = call ptr @sollang_alloc\("))
            {
                var pointer = allocation.Groups[1].Value;
                if (names.ContainsKey(pointer)) continue;
                string name;
                do { name = "%heap" + ordinal++; } while (!occupied.Add(name));
                names.Add(pointer, name);
            }
            return Regex.Replace(body, @"%v\d+(?![-A-Za-z0-9_.$])",
                match => names.GetValueOrDefault(match.Value, match.Value));
        });

    // Give actual collection labels/SSA definitions their common role spelling.
    // Only rename existing definitions and exact uses, within one function;
    // never supply an assertion marker from a declaration or a comment alone.
    static string NormalizeCollectionControlNames(string value) =>
        Regex.Replace(value, @"(?ms)^define[^\r\n]+\{.*?^\}", static function =>
        {
            var body = function.Value;
            var names = new Dictionary<string, string>(StringComparer.Ordinal);
            var occupied = Regex.Matches(body, @"%?[-A-Za-z0-9_.$]+")
                .Select(match => match.Value).ToHashSet(StringComparer.Ordinal);
            void Rename(string original, string preferred, bool label = false)
            {
                var replacement = preferred;
                for (var suffix = 0; occupied.Contains(replacement)
                    || (label && occupied.Contains("%" + replacement)); suffix++)
                    replacement = preferred + "_alias" + suffix;
                occupied.Add(replacement);
                if (label) occupied.Add("%" + replacement);
                names.Add(original, replacement);
                if (label) names.Add("%" + original, "%" + replacement);
            }
            foreach (Match label in Regex.Matches(body,
                @"(?m)^(?<name>(?<family>heap|deque)(?<id>\d+)_(?<role>up|down|copy)):\r?$"))
            {
                var name = label.Groups["name"].Value;
                if (Regex.Matches(body, @"(?m)^\s*br label %" + Regex.Escape(name) + @"\s*$").Count < 2)
                    continue;
                var family = label.Groups["family"].Value;
                var role = label.Groups["role"].Value;
                if (family == "heap" && role is "up" or "down")
                    Rename(name, "heap_" + role + "_loop" + label.Groups["id"].Value, label: true);
                else if (family == "deque" && role == "copy")
                    Rename(name, "deque_grow_copy" + label.Groups["id"].Value, label: true);
            }
            foreach (Match head in Regex.Matches(body,
                @"(?m)^\s*(?<name>%deque(?<id>\d+)_next_head) = and i64 %deque\k<id>_(?<step>head_minus_one|head_plus_one), %deque\k<id>_mask\r?$"))
            {
                var id = head.Groups["id"].Value;
                var front = head.Groups["step"].Value == "head_minus_one";
                var step = front ? "head_minus_one = sub i64 %deque" + id + "_active_head"
                                 : "head_plus_one = add i64 %deque" + id + "_head";
                if (!Regex.IsMatch(body, @"(?m)^\s*%deque" + id + "_" + Regex.Escape(step) + @", 1\r?$")
                    || !Regex.IsMatch(body, @"(?m)^\s*store i64 " + Regex.Escape(head.Groups["name"].Value)
                        + @", ptr %deque" + id + (front ? "_active_data" : "_data") + @", align 8\r?$"))
                    continue;
                Rename(head.Groups["name"].Value, "%deque_" + (front ? "front_head" : "pop_front_head") + id);
            }
            if (Regex.IsMatch(body, @"^define internal void @sollang_drop_t\d+\(%sollang\.array\.i32 %value\)")
                && new[] {
                    @"%capacity = extractvalue %sollang\.array\.i32 %value, 2",
                    @"%head = load i64, ptr %data, align 8",
                    @"%payload = getelementptr i8, ptr %data, i64 8",
                    @"%mask = sub i64 %capacity, 1",
                    @"%logical = add i64 %head, %index",
                    @"%physical = and i64 %logical, %mask",
                    @"%slot = getelementptr [^\r\n]+, ptr %payload, i64 %physical",
                    @"call void @sollang_drop_t\d+\([^\r\n]+ %element\)"
                }.All(pattern => Regex.IsMatch(body, @"(?m)^\s*" + pattern + @"\r?$")))
                Rename("%capacity", "%drop_deque_capacity");
            return Regex.Replace(body, @"%?[-A-Za-z0-9_.$]+",
                match => names.GetValueOrDefault(match.Value, match.Value));
        });

    static string NormalizeLlvmTypeIdentities(string value) =>
        Regex.Replace(
            Regex.Replace(
                Regex.Replace(
                    value,
                    @"%sollang\.(struct|enum)\.(?:t)?\d+\b",
                    "%sollang.$1.#"),
                @"@sollang_drop_\d+",
                "@sollang_drop_#"),
            @"@sollang_fn_[A-Za-z0-9_]+(?=\(|\s|$)",
            static match => Regex.Replace(
                Regex.Replace(match.Value, @"_\d+", "_#"),
                @"(?<=_t)\d+",
                "#"));

    static IEnumerable<string> ReadAssertions(string path)
    {
        return File.Exists(path)
            ? File.ReadLines(path, Encoding.UTF8).Where(line => !string.IsNullOrWhiteSpace(line))
            : [];
    }

}
