function New-SelfhostWindowsLlvmLinkPlan {
    param(
        [Parameter(Mandatory)][string]$RepositoryRoot,
        [Parameter(Mandatory)][string]$BridgePath,
        [Parameter(Mandatory)][string]$LlvmRoot,
        [string]$ManagedCompilerPath = ""
    )

    if (-not $ManagedCompilerPath) {
        $ManagedCompilerPath = Join-Path $RepositoryRoot 'src/Sollang.Compiler/bin/Release/net11.0/Sollang.Compiler.dll'
    }
    $compiler = (Resolve-Path -LiteralPath $ManagedCompilerPath -ErrorAction Stop).Path
    $toolPaths = @('clang.exe', 'lld-link.exe', 'llvm-lib.exe', 'llvm-split.exe' | ForEach-Object {
        Join-Path $LlvmRoot "bin/$_"
    })
    return @{
        Bridge = $BridgePath
        Compiler = $compiler
        CompilerSha256 = (Get-FileHash -LiteralPath $compiler -Algorithm SHA256).Hash
        LlvmRoot = $LlvmRoot
        Inputs = @($MyInvocation.MyCommand.ScriptBlock.File, $compiler) + $toolPaths
    }
}

function Invoke-SelfhostWindowsLlvmLink {
    param(
        [Parameter(Mandatory)][hashtable]$LinkPlan,
        [Parameter(Mandatory)][string]$LlvmPath,
        [Parameter(Mandatory)][string]$ExecutablePath,
        [ValidateSet('-O0', '-O1')][string]$Optimization = '-O0',
        [ValidateRange(1, 64)][int]$Jobs = 1,
        [ValidateRange(1, 3600000)][int]$TimeoutMilliseconds = 3600000
    )

    # The production linker requires a new output. Preserve the previous file
    # until linking the replacement succeeds.
    $work = "$ExecutablePath.link-$([guid]::NewGuid().ToString('N'))"
    [void][IO.Directory]::CreateDirectory($work)
    $candidate = Join-Path $work ([IO.Path]::GetFileName($ExecutablePath))
    $arguments = @($LinkPlan.Bridge, 'link', $LinkPlan.Compiler, $LinkPlan.CompilerSha256,
        $LinkPlan.LlvmRoot, $LlvmPath, $candidate, $work, $Optimization,
        $Jobs.ToString([Globalization.CultureInfo]::InvariantCulture))
    $description = "Production Windows LLVM link for $([IO.Path]::GetFileName($ExecutablePath))"
    $result = Invoke-VerificationProcessCapture -FilePath 'dotnet' -ArgumentList $arguments -Description $description -TimeoutMilliseconds $TimeoutMilliseconds
    if ($result.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        throw "Windows LLVM link failed for '$LlvmPath': $($result.Stdout)$($result.Stderr)"
    }
    [IO.File]::Move($candidate, $ExecutablePath, $true)
}
