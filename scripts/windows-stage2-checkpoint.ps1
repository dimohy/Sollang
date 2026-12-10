function Get-WindowsStage2CheckpointFingerprint {
    param(
        [Parameter(Mandatory)][string]$RepositoryRoot,
        [Parameter(Mandatory)][System.Collections.IDictionary]$Settings,
        [string[]]$InputPath = @()
    )

    . (Join-Path $PSScriptRoot 'native-exact-fixture-receipt.ps1')
    $sourceRoots = @('examples', 'src', 'selfhost', 'stdlib', 'syntax', 'tests', 'scripts',
        'global.json', 'Directory.Build.props', 'Directory.Build.targets', 'Directory.Packages.props',
        'NuGet.Config', 'docs/SPEC.md', 'docs/STDLIB_EVOLUTION.md')
    $excluded = @(':(exclude)scripts/contracts/evidence', ':(exclude)scripts/contracts/active-goal-progress.json')
    $sourcePaths = & git -C $RepositoryRoot -c core.quotepath=false ls-files --cached --others --exclude-standard -- @sourceRoots @excluded
    if ($LASTEXITCODE -ne 0) { throw 'Could not enumerate the Windows Stage2 verification inputs.' }
    $paths = @($sourcePaths | ForEach-Object { Join-Path $RepositoryRoot $_ })
    $paths += $InputPath
    $effectiveSettings = [ordered]@{}
    foreach ($field in $Settings.Keys) {
        if ($field -cne 'path') { $effectiveSettings[$field] = $Settings[$field] }
    }
    # The supervisor may adjust the shell search path without changing the
    # tools selected by any Stage2 control.
    foreach ($tool in @('git', 'dotnet', 'python', 'pwsh', 'powershell.exe', 'cmd.exe', 'wsl.exe')) {
        $resolvedTool = Get-Command $tool -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        $toolPath = if ($resolvedTool) { $resolvedTool.Source } else { '' }
        $effectiveSettings["tool.$tool"] = $toolPath
        if ($toolPath) { $paths += $toolPath }
    }
    [string[]]$orderedPaths = @($paths | Where-Object { [IO.File]::Exists($_) } | Select-Object -Unique)
    [Array]::Sort($orderedPaths, [StringComparer]::Ordinal)
    if ($env:SOLLANG_WINDOWS_STAGE2_TRACE_CHECKPOINT_INPUTS -eq '1') {
        $settingsDigest = [ordered]@{}
        foreach ($field in $effectiveSettings.Keys) {
            $bytes = [Text.Encoding]::UTF8.GetBytes([string]$effectiveSettings[$field])
            $settingsDigest[$field] = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
        }
        $pathBytes = [Text.Encoding]::UTF8.GetBytes(($orderedPaths -join [char]0))
        $trace = [ordered]@{
            settings = $settingsDigest
            inputPathCount = $orderedPaths.Count
            inputPathSha256 = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($pathBytes))
        }
        Write-Host ('[stage2 checkpoint inputs] ' + ($trace | ConvertTo-Json -Compress))
    }
    return Get-NativeExactFixtureInputFingerprint -RepositoryRoot $RepositoryRoot -InputPath $orderedPaths -Settings $effectiveSettings
}

function Get-WindowsStage2CheckpointOutputHashes {
    param([Parameter(Mandatory)][string[]]$OutputPath)

    $hashes = [ordered]@{}
    foreach ($path in $OutputPath) {
        if (-not [IO.File]::Exists($path)) { return $null }
        $hashes[$path] = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    }
    return $hashes
}

function Test-WindowsStage2Checkpoint {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string]$InputFingerprint,
        [Parameter(Mandatory)][string[]]$OutputPath
    )

    if (-not [IO.File]::Exists($Path)) { return $false }
    try {
        $record = [IO.File]::ReadAllText($Path) | ConvertFrom-Json -AsHashtable -ErrorAction Stop
    } catch [ArgumentException] {
        return $false
    }
    if ($record -isnot [Collections.IDictionary] -or $record.schemaVersion -ne 1 -or
        $record.status -cne 'passed' -or $record.inputFingerprint -cne $InputFingerprint -or
        $record.outputs -isnot [Collections.IDictionary] -or $record.outputs.Count -ne $OutputPath.Count) {
        return $false
    }
    $current = Get-WindowsStage2CheckpointOutputHashes -OutputPath $OutputPath
    foreach ($output in $OutputPath) {
        if ($null -eq $current -or $record.outputs[$output] -cne $current[$output]) { return $false }
    }
    return $true
}

function Complete-WindowsStage2Checkpoint {
    param(
        [Parameter(Mandatory)][string]$Path,
        [Parameter(Mandatory)][string]$StartFingerprint,
        [Parameter(Mandatory)][string]$EndFingerprint,
        [Parameter(Mandatory)][string[]]$OutputPath
    )

    Assert-VerificationCancellationNotRequested
    Assert-InputFingerprintStable -ExpectedFingerprint $StartFingerprint -CurrentFingerprint $EndFingerprint -Phase 'Windows Stage2 checkpoint'
    $hashes = Get-WindowsStage2CheckpointOutputHashes -OutputPath $OutputPath
    if ($null -eq $hashes) { throw 'Windows Stage2 checkpoint outputs are incomplete.' }
    Write-VerificationExecutionRecord -Path $Path -Record ([ordered]@{
        schemaVersion = 1
        status = 'passed'
        inputFingerprint = $EndFingerprint
        outputs = $hashes
    })
}
