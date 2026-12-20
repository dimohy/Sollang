[CmdletBinding()]
param([string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot))

$ErrorActionPreference = 'Stop'
$path = Join-Path $RepositoryRoot 'scripts/verify-parallel-source-text-cleanup.ps1'
$tokens = $null
$errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile($path, [ref]$tokens, [ref]$errors)
$helper = @($ast.FindAll({
    param($node)
    $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -ceq 'Get-ScalarArrayDropHelper'
}, $false))
if ($errors.Count -or $helper.Count -ne 1) { throw 'Expected one scalar array cleanup classifier.' }
. ([scriptblock]::Create($helper[0].Extent.Text))

$source = [IO.File]::ReadAllText((Join-Path $RepositoryRoot 'selfhost/llvm/text/ownership.slg')).Replace("`r`n", "`n")
$expected = @'
define internal void @sollang_drop_t0(%sollang.array.i32 %value) {
entry:
  %data = extractvalue %sollang.array.i32 %value, 0
  %length = extractvalue %sollang.array.i32 %value, 1
  call void @sollang_free(ptr %data)
  ret void
}
'@
foreach ($inputText in @($source, $source.Replace("`n", "`r`n"))) {
    if ((Get-ScalarArrayDropHelper $inputText) -cne $expected.Replace("`r`n", "`n")) {
        throw 'The scalar cleanup path must release the buffer once and skip element drops.'
    }
}
$free = '-> if { "  call void @sollang_free(ptr %data)" -> println }'
$controls = [ordered]@{
    obsoleteGuard = $source.Replace('dropType.first -> requiresOwnedDropCall(context, state)', 'dropType.first >= 0')
    wrongIndex = $source.Replace('%data = extractvalue %sollang.array.i32 %value, 0', '%data = extractvalue %sollang.array.i32 %value, 1')
    missingFree = $source.Replace($free, '')
    doubleFree = $source.Replace($free, "$free`n                            $free")
    wrongKind = $source.Replace('dropType.kind == 3 or (dropType.kind == 7', 'dropType.kind == 12 or (dropType.kind == 7')
    ambiguous = $source + "`n" + $source
}
foreach ($test in $controls.GetEnumerator()) {
    if ($test.Value -ceq $source) { throw "Control did not change the source: $($test.Key)" }
    try { Get-ScalarArrayDropHelper $test.Value | Out-Null }
    catch {
        if ($_.Exception.Message -notlike 'Expected one growable-array cleanup*') { throw }
        continue
    }
    throw "Accepted invalid scalar array cleanup: $($test.Key)"
}
Write-Host "[parallel cleanup contract] PASS 2 source forms and $($controls.Count) invalid controls."
