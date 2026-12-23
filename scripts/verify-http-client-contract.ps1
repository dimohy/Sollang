[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$root = [System.IO.Path]::GetFullPath($RepositoryRoot)
$contractPath = Join-Path $root "scripts\contracts\http-client.json"
$schemaPath = Join-Path $root "scripts\contracts\http-client.schema.json"
$contractText = [System.IO.File]::ReadAllText($contractPath)
if (-not (Test-Json -Json $contractText -SchemaFile $schemaPath)) {
    throw "HTTP client contract does not satisfy its schema"
}
$contract = $contractText | ConvertFrom-Json
foreach ($relativePath in $contract.sources) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $relativePath) -PathType Leaf)) {
        throw "HTTP client source is missing: $relativePath"
    }
}
$fixturePath = Join-Path $root "examples\regression\$($contract.fixture).slg"
$expectedPath = Join-Path $root "examples\regression\expected\$($contract.fixture).stdout.txt"
$poolFixturePath = Join-Path $root $contract.poolFixture
$poolExpectedPath = [System.IO.Path]::ChangeExtension($poolFixturePath, '.stdout.txt')
$responseControlFixturePath = Join-Path $root $contract.responseControlFixture
$responseControlExpectedPath = [System.IO.Path]::ChangeExtension($responseControlFixturePath, '.stdout.txt')
$sendControlFixturePath = Join-Path $root $contract.sendControlFixture
$sendControlExpectedPath = [System.IO.Path]::ChangeExtension($sendControlFixturePath, '.stdout.txt')
$connectControlFixturePath = Join-Path $root $contract.connectControlFixture
$connectControlExpectedPath = [System.IO.Path]::ChangeExtension($connectControlFixturePath, '.stdout.txt')
$asyncHeadFixturePath = Join-Path $root $contract.asyncHeadFixture
$asyncHeadExpectedPath = [System.IO.Path]::ChangeExtension($asyncHeadFixturePath, '.stdout.txt')
$asyncTransferFixturePath = Join-Path $root $contract.asyncTransferFixture
$asyncTransferExpectedPath = [System.IO.Path]::ChangeExtension($asyncTransferFixturePath, '.stdout.txt')
$redirectFixturePath = Join-Path $root $contract.redirectFixture
$redirectExpectedPath = [System.IO.Path]::ChangeExtension($redirectFixturePath, '.stdout.txt')
$contentFixturePath = Join-Path $root $contract.contentDecodingFixture
$contentExpectedPath = [System.IO.Path]::ChangeExtension($contentFixturePath, '.stdout.txt')
$socketConnectFixturePath = Join-Path $root $contract.socketConnectFixture
$socketConnectExpectedPath = [System.IO.Path]::ChangeExtension($socketConnectFixturePath, '.stdout.txt')
foreach ($path in @(
    $fixturePath, $expectedPath, $poolFixturePath, $poolExpectedPath,
    $responseControlFixturePath, $responseControlExpectedPath, $sendControlFixturePath, $sendControlExpectedPath,
    $connectControlFixturePath, $connectControlExpectedPath, $asyncHeadFixturePath, $asyncHeadExpectedPath,
    $asyncTransferFixturePath, $asyncTransferExpectedPath, $redirectFixturePath, $redirectExpectedPath,
    $contentFixturePath, $contentExpectedPath,
    $socketConnectFixturePath, $socketConnectExpectedPath
)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "HTTP client evidence is missing: $path"
    }
}

$source = [System.IO.File]::ReadAllText((Join-Path $root "stdlib\std\net\http\client.slg"))
foreach ($required in @(
    "namespace std.net.http.client",
    "public struct ClientOptions",
    "public struct PoolOptions",
    "public struct Pool",
    "public struct Client",
    "public struct Exchange",
    "public struct Response",
    "public struct ResponseBody",
    "public enum ResponseOutcome",
    "Reusable(Client)",
    "public connect: self",
    "public connectBefore: self",
    "public send: move self",
    "public sendBefore: move self",
    "public sendBefore: mut self",
    "public close: move self",
    "public receive: move self",
    "public receiveBefore: move self",
    "public openBody: move self",
    "public readInto: mut self",
    "public readIntoBefore: move self",
    "public struct IoControl",
    "public struct AsyncHeadReader",
    "public enum AsyncHeadProgress",
    "public beginReceive: move self, cancellation: asyncio.Cancellation",
    "public read: move self -> async Result<AsyncHeadProgress, Error>",
    "public struct AsyncRequestWriter",
    "public enum AsyncWriteProgress",
    "public beginSend: move self, head: move request.RequestHead, content: move [UInt8; ~]",
    "public write: move self -> async Result<AsyncWriteProgress, Error>",
    "public struct AsyncBodyReader",
    "public openBody: move self, bufferBytes: Int -> Result<AsyncBodyReader, Error>",
    "public read: move self, output: move [UInt8; ~] -> async Result<AsyncBodyRead, Error>",
    "public finish: move self",
    "public retain: mut self, outcome: move ResponseOutcome",
    "samePoolEndpoint(endpoint, origin.endpoint)",
    "RequestBodyLengthMismatch",
    "BodyNotComplete",
    "UnexpectedResponseBytes",
    "response.head -> allowsPersistence",
    "not untilClose",
    "initialLeftover > 0 or receivedLeftover > 0"
)) {
    if (-not $source.Contains($required, [System.StringComparison]::Ordinal)) {
        throw "HTTP client implementation is missing: $required"
    }
}
$headSource = [System.IO.File]::ReadAllText((Join-Path $root "stdlib\std\net\http.slg"))
foreach ($required in @(
    "public allowsPersistence: self",
    'fieldValueHasToken(index!, "close")',
    'fieldValueHasToken(index!, "keep-alive")'
)) {
    if (-not $headSource.Contains($required, [System.StringComparison]::Ordinal)) {
        throw "HTTP response persistence rule is missing: $required"
    }
}
foreach ($forbidden in @(
    "public connect options",
    "public send client",
    "public receive exchange",
    "public openBody response",
    "public finish body",
    "import std.net.dns",
    "import std.net.tls",
    "import std.net.http.redirect",
    "import std.compress",
    "AutomaticFallback"
)) {
    if ($source.Contains($forbidden, [System.StringComparison]::Ordinal)) {
        throw "HTTP client violates its instance or explicit-policy contract: $forbidden"
    }
}

$fixture = [System.IO.File]::ReadAllText($fixturePath)
foreach ($required in @(
    'requestHead("/one", request.ConnectionMode.Persistent)',
    'requestHead("/two", request.ConnectionMode.Close)',
    '"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\none"',
    '"HTTP/1.1 200 OK\r\nContent-Length: 3\r\nConnection: close\r\n\r\ntwo"',
    "Reusable(value)",
    "closedOutcome",
    '"http-client-reuse=ok"'
)) {
    if (-not $fixture.Contains($required, [System.StringComparison]::Ordinal)) {
        throw "HTTP client fixture no longer proves: $required"
    }
}

$asyncHeadFixture = [System.IO.File]::ReadAllText($asyncHeadFixturePath)
foreach ($required in @(
    "beginReceive(",
    '"async-head=complete"',
    '"async-head=parked-cancel-closed"'
)) {
    if (-not $asyncHeadFixture.Contains($required, [System.StringComparison]::Ordinal)) {
        throw "HTTP client async head fixture no longer proves: $required"
    }
}

$asyncTransferFixture = [System.IO.File]::ReadAllText($asyncTransferFixturePath)
foreach ($expected in [System.IO.File]::ReadLines($asyncTransferExpectedPath)) {
    if (-not $asyncTransferFixture.Contains('"' + $expected + '"', [System.StringComparison]::Ordinal)) {
        throw "HTTP client async transfer fixture no longer reports: $expected"
    }
}

$redirectSource = [System.IO.File]::ReadAllText((Join-Path $root "stdlib\std\net\http\redirect.slg"))
foreach ($required in @(
    "namespace std.net.http.redirect",
    "public struct RedirectPolicy",
    "public enum Decision",
    "Follow(RedirectStep)",
    "Refuse(Refusal)",
    "public decide: self, base: Base, method: Text, status: Int, location: Text, hop: Int -> Decision",
    "hop >= self.maxHops",
    "not self.allowSchemeDowngrade",
    "self.allowCrossOrigin",
    "dropsCredentials: not sameOrigin",
    "hasDotSegment"
)) {
    if (-not $redirectSource.Contains($required, [System.StringComparison]::Ordinal)) {
        throw "HTTP redirect policy is missing: $required"
    }
}
foreach ($forbidden in @("import std.net.socket", "import std.io.socket", "import std.net.http.client", "uses Network")) {
    if ($redirectSource.Contains($forbidden, [System.StringComparison]::Ordinal)) {
        throw "HTTP redirect policy must stay pure: $forbidden"
    }
}
$redirectFixture = [System.IO.File]::ReadAllText($redirectFixturePath)
$redirectLabels = @([System.IO.File]::ReadLines($redirectExpectedPath) | ForEach-Object { ($_ -split ':', 2)[0] })
foreach ($label in @('post-302', 'post-307-relative', 'head-303-query', 'downgrade', 'cross-origin', 'cross-origin-allowed', 'missing', 'dot-segment', 'userinfo', 'hops')) {
    if ($label -notin $redirectLabels -or -not $redirectFixture.Contains('"' + $label + '"', [System.StringComparison]::Ordinal)) {
        throw "HTTP redirect fixture no longer proves: $label"
    }
}

$contentSource = [System.IO.File]::ReadAllText((Join-Path $root "stdlib\std\net\http\content.slg"))
foreach ($required in @(
    "namespace std.net.http.content",
    "public struct DecodingPolicy",
    "public struct ContentDecoder",
    "public coding: self, value: Text -> Result<Coding, Error>",
    "public decoder: self, coding: Coding -> Result<ContentDecoder, Error>",
    "public write: mut self, input: [UInt8] -> Result<Int, Error>",
    "public finish: move self, output: mut [UInt8; ~] -> Result<Int, Error>",
    "model.Error.MultipleCodings",
    "model.Error.EncodedLimitExceeded",
    "model.Error.DecodedLimitExceeded",
    "model.Error.ExpansionRatioExceeded"
)) {
    if (-not $contentSource.Contains($required, [System.StringComparison]::Ordinal)) {
        throw "HTTP content decoding policy is missing: $required"
    }
}
foreach ($forbidden in @("import std.net.socket", "import std.io.socket", "import std.net.http.client", "uses Network")) {
    if ($contentSource.Contains($forbidden, [System.StringComparison]::Ordinal)) {
        throw "HTTP content decoding policy must stay transport-free: $forbidden"
    }
}
$contentFixture = [System.IO.File]::ReadAllText($contentFixturePath)
$contentExpected = @([System.IO.File]::ReadLines($contentExpectedPath))
foreach ($expected in @(
    'field stacked=multiple-codings',
    'field unknown=unknown-coding',
    'field not-accepted=not-accepted',
    'decode gzip=ok,in=623,out=600,valid=true',
    'decode gzip-encoded-limit=encoded-limit,kept=1',
    'decode br=ok,in=604,out=600,valid=true',
    'decode zstd=ok,in=617,out=600,valid=true',
    'decode zstd-decoded-limit=zstd-error,kept=1',
    'decode zstd-ratio=expansion-ratio,kept=1',
    'decode zstd-ratio-allowed=ok,in=10,out=200,valid=true'
)) {
    $label = ($expected -split '=', 2)[0] -replace '^(field|decode) ', ''
    if ($expected -notin $contentExpected -or -not $contentFixture.Contains('"' + $label + '"', [System.StringComparison]::Ordinal)) {
        throw "HTTP content decoding fixture no longer proves: $expected"
    }
}

$nativeBatch = [System.IO.File]::ReadAllText((Join-Path $root "scripts\verify-native-exact-fixture-batch.ps1"))
if (-not $nativeBatch.Contains($contract.fixture, [System.StringComparison]::Ordinal)) {
    throw "native exact batch does not retain $($contract.fixture)"
}
foreach ($gateName in @(
    "verify-selfhost-stage2.ps1",
    "verify-selfhost-stage3.ps1",
    "verify-selfhost-stage2-linux.ps1",
    "verify-selfhost-stage3-linux.ps1"
)) {
    $gate = [System.IO.File]::ReadAllText((Join-Path $root "scripts\$gateName"))
    if (-not $gate.Contains("verify-http-client-contract.ps1", [System.StringComparison]::Ordinal)) {
        throw "$gateName does not run the HTTP client contract preflight"
    }
}

Write-Host "[HTTP client contract] PASS $($contract.surfaces.Count) surfaces, $($contract.invariants.Count) invariants, direct, pooled and I/O control fixtures."
