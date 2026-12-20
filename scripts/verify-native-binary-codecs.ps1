[CmdletBinding()]
param(
    [string]$Compiler,
    [string]$LlvmHome,
    [string]$OutputDirectory
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot "verification-process.ps1")
. (Join-Path $PSScriptRoot "ArtifactLifecycle.ps1")

$repoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Compiler)) {
    $Compiler = Join-Path $repoRoot "artifacts\example-tests\selfhost-stage3.exe"
}
if ([string]::IsNullOrWhiteSpace($LlvmHome)) {
    $LlvmHome = Join-Path $repoRoot ".tools\llvm-22.1.8"
}
$Compiler = [System.IO.Path]::GetFullPath($Compiler)
$LlvmHome = [System.IO.Path]::GetFullPath($LlvmHome)
$llvmAs = Join-Path $LlvmHome "bin\llvm-as.exe"
$stdlibRoot = Join-Path $repoRoot 'stdlib'
foreach ($required in @($Compiler, $llvmAs)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "native binary-codec dependency is missing: $required"
    }
}

$ownsOutput = [string]::IsNullOrWhiteSpace($OutputDirectory)
if ($ownsOutput) {
    # A semantic cache belongs to one compiler and declaration fingerprint.
    # An earlier stage's cache must never change this cold-build check.
    $artifacts = Join-Path $repoRoot ('artifacts/scratch/native-binary-codecs-' + [guid]::NewGuid().ToString('N'))
    Initialize-ArtifactOutput -OutputDirectory $artifacts
} else {
    $artifacts = [IO.Path]::GetFullPath($OutputDirectory, $repoRoot)
    $scratch = (Join-Path $repoRoot 'artifacts\scratch') + [IO.Path]::DirectorySeparatorChar
    if (-not $artifacts.StartsWith($scratch, [StringComparison]::OrdinalIgnoreCase) -or (Test-Path -LiteralPath $artifacts)) {
        throw 'OutputDirectory must be a fresh directory under artifacts/scratch'
    }
}
New-Item -ItemType Directory -Path $artifacts | Out-Null
Write-Host "[native binary] Output: $artifacts"

function Invoke-CodecBuild {
    param(
        [string]$Source,
        [string]$Executable,
        [string]$Optimization
    )

    $process = Invoke-VerificationProcessCapture `
        -FilePath $Compiler `
        -ArgumentList @('build', $Source, '-o', $Executable, '--target', 'windows-x64', '--llvm', $LlvmHome,
            '--stdlib', $stdlibRoot, "-$Optimization", '--keep-temps') `
        -WorkingDirectory $repoRoot `
        -Description "native binary codec $Optimization build"
    if ($process.ExitCode -ne 0) {
        throw "native compiler exited with $($process.ExitCode).`n$($process.Stdout)$($process.Stderr)"
    }
    if ($process.Stderr.Length -ne 0) {
        throw "native compiler emitted diagnostics for a passing binary-codec fixture.`n$($process.Stderr)"
    }
    $stdout = "$Executable.build.stdout.txt"
    [IO.File]::WriteAllText($stdout, $process.Stdout, [Text.UTF8Encoding]::new($false))
    $telemetry = Invoke-VerificationProcessCapture -FilePath 'python' `
        -ArgumentList @('-B', (Join-Path $PSScriptRoot 'verification_build_stdout.py'), '--stdout-path', $stdout,
            '--binary-path', $Executable, '--compiler-side', 'selfhost') `
        -Description "native binary codec $Optimization build output"
    if ($telemetry.ExitCode -ne 0 -or $telemetry.Stderr.Length -ne 0) {
        throw "unexpected build output for $Executable. $($telemetry.Stderr)"
    }
    $llvmPath = "$Executable.ll"
    & (Join-Path $PSScriptRoot 'verify-llvm-direct-call-closure.ps1') -LlvmPath $llvmPath
    & $llvmAs $llvmPath -o "$Executable.bc"
    if ($LASTEXITCODE -ne 0) { throw "native codec LLVM assembly failed: $llvmPath" }
}

function Assert-NormalizedOutput {
    param(
        [string]$Executable,
        [string]$ExpectedPath,
        [string]$Label
    )

    $run = Invoke-VerificationProcessCapture `
        -FilePath $Executable `
        -Description "$Label executable"
    $actual = $run.Stdout.Replace("`r`n", "`n")
    if ($run.ExitCode -ne 0 -or $run.Stderr.Length -ne 0) {
        throw "$Label exited with $($run.ExitCode).`n$($run.Stderr)"
    }
    $expected = [System.IO.File]::ReadAllText($ExpectedPath).Replace("`r`n", "`n")
    if ($actual -cne $expected) {
        throw "$Label output mismatch.`nExpected:`n$expected`nActual:`n$actual"
    }
}

$cases = @(
    [ordered]@{
        Name = "binary"
        Source = Join-Path $repoRoot "examples\regression\1085-binary-reader-writer-instances.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1085-binary-reader-writer-instances.stdout.txt"
        RequireAllocationFreeStart = $false
    },
    [ordered]@{
        Name = "crc32"
        Source = Join-Path $repoRoot "examples\regression\1086-crc32-policy-hasher-instances.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1086-crc32-policy-hasher-instances.stdout.txt"
        RequireAllocationFreeStart = $false
    },
    [ordered]@{
        Name = "crc32-byte-input"
        Source = Join-Path $repoRoot "scripts\probes\binary-checksum-codecs\crc32-byte-input.slg"
        Expected = Join-Path $repoRoot "scripts\probes\binary-checksum-codecs\crc32-byte-input.stdout.txt"
        RequireAllocationFreeStart = $false
    },
    [ordered]@{
        Name = "crc32-fixed"
        Source = Join-Path $repoRoot "examples\regression\1087-crc32-fixed-input-instance-o0.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1087-crc32-fixed-input-instance-o0.stdout.txt"
        RequireAllocationFreeStart = $true
        FixedPayloadBytes = 9
    },
    [ordered]@{
        Name = "xxhash64"
        Source = Join-Path $repoRoot "examples\regression\1228-xxhash64-streaming.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1228-xxhash64-streaming.stdout.txt"
        RequireAllocationFreeStart = $false
    },
    [ordered]@{
        Name = "uint32-interpolation"
        Source = Join-Path $repoRoot "examples\regression\1089-unsigned32-interpolation-contexts.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1089-unsigned32-interpolation-contexts.stdout.txt"
        RequireAllocationFreeStart = $false
    },
    [ordered]@{
        Name = "gzip-crc32-parity"
        Source = Join-Path $repoRoot "examples\regression\1090-gzip-public-crc32-parity.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1090-gzip-public-crc32-parity.stdout.txt"
        RequireAllocationFreeStart = $false
    },
    [ordered]@{
        Name = "interpolation-chained-enum-method"
        Source = Join-Path $repoRoot "examples\regression\1092-interpolation-chained-enum-method.slg"
        Expected = Join-Path $repoRoot "examples\regression\expected\1092-interpolation-chained-enum-method.stdout.txt"
        RequireAllocationFreeStart = $false
    }
)

$contractPath = Join-Path $PSScriptRoot 'contracts/binary-checksum-codecs.json'
$contract = Get-Content -Raw -LiteralPath $contractPath | ConvertFrom-Json
if (@($contract.negativeProbes).Count -ne $contract.executionMatrix.negativeTotal) { throw 'negative probe count mismatch' }

function Get-CodecInputHashes {
    $paths = @($Compiler, $llvmAs, (Join-Path $LlvmHome 'bin/clang.exe'), $PSCommandPath, $contractPath,
        (Join-Path $PSScriptRoot 'verification-process.ps1'), (Join-Path $PSScriptRoot 'verification_build_stdout.py'),
        (Join-Path $PSScriptRoot 'verify-llvm-direct-call-closure.ps1'))
    $paths += @($cases | ForEach-Object { $_.Source; $_.Expected })
    $paths += @($contract.negativeProbes | ForEach-Object { Join-Path $repoRoot $_.source })
    $paths += @(Get-ChildItem -LiteralPath $stdlibRoot -Recurse -File -Filter '*.slg' | ForEach-Object FullName)
    $hashes = [ordered]@{}
    foreach ($item in Get-FileHash -LiteralPath $paths -Algorithm SHA256) { $hashes[$item.Path] = $item.Hash }
    return $hashes
}

$inputHashes = Get-CodecInputHashes
$verified = [Collections.Generic.List[object]]::new()
$caseIndex = 0
foreach ($case in $cases) {
    $caseIndex++
    Write-Host "[native binary $caseIndex/$($cases.Count)] Emit and verify $($case.Name)."
    $unoptimizedExecutable = Join-Path $artifacts "$($case.Name)-O0.exe"
    Invoke-CodecBuild -Source $case.Source -Executable $unoptimizedExecutable -Optimization 'O0'
    $llvmPath = "$unoptimizedExecutable.ll"
    if ($case.RequireAllocationFreeStart) {
        $llvmLines = [System.IO.File]::ReadAllLines($llvmPath)
        $startLine = -1
        for ($lineIndex = 0; $lineIndex -lt $llvmLines.Count; $lineIndex++) {
            if ($llvmLines[$lineIndex] -match '^define (?:dso_local )?i32 @(?:sollang_start|main)\(') {
                $startLine = $lineIndex
                break
            }
        }
        if ($startLine -lt 0) {
            throw "$($case.Name) has no executable entry definition"
        }
        $startEnd = $startLine + 1
        while ($startEnd -lt $llvmLines.Count -and $llvmLines[$startEnd] -ne "}") {
            $startEnd++
        }
        if ($startEnd -ge $llvmLines.Count) {
            throw "$($case.Name) executable entry definition is unterminated"
        }
        $startBody = [string]::Join("`n", $llvmLines[$startLine..$startEnd])
        $functionBodies = @{}
        for ($functionLine = 0; $functionLine -lt $llvmLines.Count; $functionLine++) {
            if ($llvmLines[$functionLine] -notmatch '^define [^@]*@([^\(]+)\(') { continue }
            $functionName = $Matches[1]
            $functionEnd = $functionLine + 1
            while ($functionEnd -lt $llvmLines.Count -and $llvmLines[$functionEnd] -ne "}") {
                $functionEnd++
            }
            if ($functionEnd -ge $llvmLines.Count) {
                throw "$($case.Name) function '$functionName' is unterminated"
            }
            $functionBodies[$functionName] = [string]::Join("`n", $llvmLines[$functionLine..$functionEnd])
            $functionLine = $functionEnd
        }
        $entryName = if ($llvmLines[$startLine] -match '@([^\(]+)\(') { $Matches[1] } else { throw "$($case.Name) executable entry name is malformed" }
        $pendingFunctions = [System.Collections.Generic.Stack[string]]::new()
        $pendingFunctions.Push($entryName)
        $visitedFunctions = [System.Collections.Generic.HashSet[string]]::new([System.StringComparer]::Ordinal)
        while ($pendingFunctions.Count -gt 0) {
            $reachableName = $pendingFunctions.Pop()
            if (-not $visitedFunctions.Add($reachableName)) { continue }
            $reachableBody = $functionBodies[$reachableName]
            if ($reachableBody -match '\b(?:call|invoke) [^\r\n]*@(?:sollang_alloc|sollang_free|malloc|realloc|free)\(') {
                throw "$($case.Name) reachable instance path allocates or frees heap memory at O0 in '$reachableName'"
            }
            if ($reachableBody -match '\b(?:call|invoke) [^\r\n]*%[A-Za-z0-9_.$]+\(') {
                throw "$($case.Name) reachable instance path uses indirect dispatch at O0 in '$reachableName'"
            }
            foreach ($callMatch in [regex]::Matches($reachableBody, '\b(?:call|invoke) [^\r\n]*@([A-Za-z0-9_.$]+)\(')) {
                $calledName = $callMatch.Groups[1].Value
                if ($functionBodies.ContainsKey($calledName) -and -not $visitedFunctions.Contains($calledName)) {
                    $pendingFunctions.Push($calledName)
                }
            }
        }
        $startLines = $llvmLines[$startLine..$startEnd]
        $firstLoopLabel = -1
        $fixedPayloadAllocas = @()
        $payloadBytes = $case.FixedPayloadBytes
        $literalPayload = "\[${payloadBytes} x i8\]"
        $plannedSlots = [regex]::Matches($startBody, "call void @llvm\.lifetime\.start\.p0\(i64 $payloadBytes, ptr (%stack_slot\d+)\)") |
            ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique
        for ($bodyLineIndex = 0; $bodyLineIndex -lt $startLines.Count; $bodyLineIndex++) {
            if ($firstLoopLabel -lt 0 -and $startLines[$bodyLineIndex] -match '^while\d+_header:$') {
                $firstLoopLabel = $bodyLineIndex
            }
            if ($startLines[$bodyLineIndex] -match "_data = alloca $literalPayload" -or
                ($startLines[$bodyLineIndex] -match "^\s*(%stack_slot\d+) = alloca $literalPayload" -and $Matches[1] -cin $plannedSlots)) {
                $fixedPayloadAllocas += $bodyLineIndex
            }
        }
        if ($firstLoopLabel -lt 0 -or $fixedPayloadAllocas.Count -eq 0) {
            throw "$($case.Name) does not exercise fixed storage inside a loop"
        }
        if ($fixedPayloadAllocas | Where-Object { $_ -gt $firstLoopLabel }) {
            throw "$($case.Name) fixed payload alloca was not hoisted before the loop"
        }
    }

    Assert-NormalizedOutput $unoptimizedExecutable $case.Expected "$($case.Name) O0"
    $optimizedExecutable = Join-Path $artifacts "$($case.Name)-O2.exe"
    Invoke-CodecBuild -Source $case.Source -Executable $optimizedExecutable -Optimization 'O2'
    Assert-NormalizedOutput $optimizedExecutable $case.Expected "$($case.Name) O2"
    foreach ($optimization in 'O0', 'O2') {
        $verified.Add([ordered]@{ id = "$($case.Name)-$optimization"; passed = $true })
    }
}

foreach ($probe in $contract.negativeProbes) {
    $negative = Join-Path $artifacts $probe.id
    New-Item -ItemType Directory -Path $negative -Force | Out-Null
    $exitPath = Join-Path $negative 'probe.exe'
    $compile = Invoke-VerificationProcessCapture -FilePath $Compiler `
        -ArgumentList @('build', (Join-Path $repoRoot $probe.source), '-o', $exitPath, '--target', 'windows-x64',
            '--llvm', $LlvmHome, '--stdlib', $stdlibRoot, '-O0', '--keep-temps') `
        -WorkingDirectory $repoRoot -Description "native binary $($probe.id) private state"
    $unexpected = @(Get-ChildItem -LiteralPath $negative -File -Recurse -Force |
        Where-Object { $_.Name -match '\.(ll|bc|obj|o|exe)(\.|$)' })
    if ($compile.ExitCode -ne 1 -or $compile.Stdout.Length -ne 0 -or $unexpected.Count -ne 0 -or
        $compile.Stderr.Replace("`r`n", "`n") -cne ($probe.diagnostic + "`n")) {
        throw "private state diagnostic mismatch for $($probe.id). $($compile.Stdout)$($compile.Stderr)"
    }
    Write-Host "[native binary] PASS $($probe.id)"
    $verified.Add([ordered]@{ id = $probe.id; passed = $true; diagnostic = $probe.diagnostic })
}

if ($ownsOutput) {
    $current = Get-CodecInputHashes
    if ($inputHashes.Count -ne $current.Count) { throw 'native binary input set changed' }
    foreach ($path in $inputHashes.Keys) {
        if ($inputHashes[$path] -cne $current[$path]) { throw "native binary input changed: $path" }
    }
    $generated = [ordered]@{}
    foreach ($file in Get-ChildItem -LiteralPath $artifacts -Recurse -Force -File) {
        if ($file.Extension -in '.exe', '.ll', '.bc', '.semantic', '.cgu') {
            $generated[$file.FullName] = (Get-FileHash -LiteralPath $file.FullName).Hash
        }
    }
    # The capture helper waits for process shutdown. Assembly and closure checks run synchronously.
    $record = [ordered]@{
        schemaVersion = 1; status = 'passed'; outputDirectory = $artifacts
        total = 2 * $cases.Count + $contract.executionMatrix.negativeTotal; completed = $verified.Count
        cases = $verified; inputsStable = $true; processesStopped = $true
        inputHashes = $inputHashes; generatedOutputHashes = $generated
    }
    Write-VerificationExecutionRecord -Path (Join-Path $artifacts 'result.json') -Record $record
    Complete-VerifiedArtifactOutput -OutputDirectory $artifacts | Out-Host
}

Write-Host "[native binary] PASS binary, CRC32, XXH64, GZIP checksum parity, UInt32 interpolation, and chained enum-method interpolation at O0/O2; fixed-input Hasher path is heap-allocation-free, direct-dispatch, and function-entry-hoisted at O0."
