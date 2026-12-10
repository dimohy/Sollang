namespace Sollang.Compiler;

internal enum CompilationTarget
{
    WindowsX64,
    LinuxX64,
    Wasm32Browser,
    LinuxArm64
}

internal static class CompilationTargetExtensions
{
    public static bool IsLinux(this CompilationTarget target) =>
        target is CompilationTarget.LinuxX64 or CompilationTarget.LinuxArm64;
}
