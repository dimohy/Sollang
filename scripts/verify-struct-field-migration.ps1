[CmdletBinding()]
param(
    [string]$RepositoryRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$root = [System.IO.Path]::GetFullPath($RepositoryRoot)
$sourceRoots = @("stdlib", "selfhost", "examples", "tests") |
    ForEach-Object { Join-Path $root $_ } |
    Where-Object { Test-Path -LiteralPath $_ -PathType Container }

function Get-PrivateStructField {
    param([Parameter(Mandatory)][string]$Text)

    $headers = [regex]::Matches(
        $Text,
        '(?m)\bpublic\s+(?:opaque\s+)?struct\s+([A-Za-z_][A-Za-z0-9_.]*)\s*\{')
    foreach ($header in $headers) {
        $openBrace = $Text.IndexOf('{', $header.Index)
        if ($openBrace -lt 0) { continue }

        $depth = 1
        $index = $openBrace + 1
        $lineComment = $false
        while ($index -lt $Text.Length -and $depth -gt 0) {
            $character = $Text[$index]
            if ($lineComment) {
                if ($character -eq "`n") { $lineComment = $false }
                $index++
                continue
            }
            if ($character -eq '#') {
                $lineComment = $true
                $index++
                continue
            }
            if ($character -eq '{') {
                $depth++
                $index++
                continue
            }
            if ($character -eq '}') {
                $depth--
                $index++
                continue
            }
            if ($depth -ne 1 -or
                -not ([char]::IsLetter($character) -or $character -eq '_')) {
                $index++
                continue
            }

            $identifierStart = $index
            $index++
            while ($index -lt $Text.Length -and
                ([char]::IsLetterOrDigit($Text[$index]) -or $Text[$index] -eq '_')) {
                $index++
            }
            $afterIdentifier = $index
            while ($afterIdentifier -lt $Text.Length -and
                [char]::IsWhiteSpace($Text[$afterIdentifier])) {
                $afterIdentifier++
            }
            if ($afterIdentifier -ge $Text.Length -or $Text[$afterIdentifier] -ne ':') {
                continue
            }

            $beforeIdentifier = $identifierStart - 1
            while ($beforeIdentifier -ge 0 -and [char]::IsWhiteSpace($Text[$beforeIdentifier])) {
                $beforeIdentifier--
            }
            $previousEnd = $beforeIdentifier + 1
            while ($beforeIdentifier -ge 0 -and
                ([char]::IsLetterOrDigit($Text[$beforeIdentifier]) -or $Text[$beforeIdentifier] -eq '_')) {
                $beforeIdentifier--
            }
            $previous = if ($previousEnd -gt $beforeIdentifier + 1) {
                $Text.Substring($beforeIdentifier + 1, $previousEnd - $beforeIdentifier - 1)
            } else { "" }
            if ($previous -cne 'public') {
                $header.Groups[1].Value + '.' + $Text.Substring($identifierStart, $index - $identifierStart)
            }
        }
    }
}

$expectedPrivateFields = [ordered]@{
    # Session input/document/shutdown state changes through newSession/accept;
    # callers observe only the exported finished and exitCode fields.
    'selfhost/cli_language_server.slg' = 4
    # Exact floating encodings are constructed, written and negated by this module.
    'selfhost/llvm/floating_literals.slg' = 2
    # Check the identities of index fields as well as their counts. Swapping a
    # private table and a public traversal field must fail even at equal counts.
    'selfhost/semantic/call_resolution_sources.slg' = @(
        'ownerTypes', 'primaryMatches', 'traitAsts', 'hasNamedTrait',
        'methodSymbols', 'methodStarts', 'methodCounts',
        'openFunctionSymbols', 'openFunctionStarts', 'openFunctionCounts',
        'importReachability', 'sameSourceNamespace'
    ) | ForEach-Object { "TypedMethodDeclarationFacts.$_" }
    'selfhost/semantic/calls.slg' = @(
        'ModuleCallFacts.declarations', 'ModuleCallFacts.references', 'ModuleCallFacts.intrinsicNames',
        'SourceCallRows.offsets', 'SourceCallRows.nodes'
    )
    'selfhost/semantic/expression_type_ids_resolution_phases.slg' = @(
        'ContextualRecordIndex.records', 'ContextualRecordIndex.propagations', 'ContextualRecordIndex.unaryOperands'
    )
    'selfhost/syntax/parser.slg' = @('ParserTables.program', 'ParserTables.offsets', 'ParserTables.keywords')
    # Token fixtures expose representation through make/value instance methods;
    # making raw public would change the intended method-dispatch boundary.
    'examples/regression/2000-selfhost-pre-ir-interpolation-call-receiver.slg' = 1
    'examples/regression/2001-selfhost-pre-ir-interpolation-call-target.slg' = 1
    'examples/regression/2008-selfhost-pre-ir-interpolation-indexed-call-target.slg' = 1
    'examples/regression/2012-selfhost-pre-ir-interpolation-index-binding-call-target.slg' = 1
    'examples/regression/2013-interpolated-call-result-instance-method.slg' = 1
    'examples/regression/2015-interpolated-compound-index-instance-method.slg' = 1
    'examples/regression/2018-interpolated-function-parameter-instance-method.slg' = 1
    'examples/regression/diagnostics/2014-interpolated-call-result-method-extra-argument.slg' = 1
    'examples/regression/diagnostics/2016-interpolated-compound-index-method-extra-argument.slg' = 1
    'examples/regression/diagnostics/2017-interpolated-compound-invalid-index-before-method.slg' = 1
    'examples/regression/diagnostics/2019-interpolated-function-parameter-method-extra-argument.slg' = 1
    # Embedded admission mocks never expose their SourceText representation;
    # dictionary-header identity intentionally includes private field types.
    'examples/regression/2514-main-only-call-admission.slg' = 3
    'examples/regression/2766-dictionary-declaration-header-identity.slg' = 2
    # Associated-member diagnostics exercise a method rather than field access.
    'examples/regression/diagnostics/sample/2063-associated_member.slg' = 1
    # Only the checked plan compiler/evaluator may mutate instruction topology or slots.
    'selfhost/semantic/constant_expressions.slg' = 2
    # QUIC keys, packet numbers, ranges, stream and loss state, identifiers and
    # paths change only together, by received packets, sent packets and time.
    'stdlib/std/net/quic/client.slg' = 12
    'stdlib/std/net/quic/core.slg' = 65
    'stdlib/std/net/quic/identifiers.slg' = 17
    'stdlib/std/net/quic/initiator.slg' = 4
    'stdlib/std/net/quic/paths.slg' = 3
    'stdlib/std/net/quic/protector.slg' = 16
    'stdlib/std/net/quic/ranges.slg' = 3
    'stdlib/std/net/quic/receive_buffer.slg' = 7
    'stdlib/std/net/quic/recovery.slg' = 12
    'stdlib/std/net/quic/send_buffer.slg' = 9
    'stdlib/std/net/quic/server.slg' = 26
    'stdlib/std/net/quic/streams.slg' = 8
    'stdlib/std/net/quic/transport_parameters.slg' = 1
    # HMAC owns both hash states; callers use update/finish without replacing them.
    'stdlib/std/crypto/hmac_sha256.slg' = 2
    # Keep prepared key material, the hash input and validated curve coordinates
    # inside the modules that check their encoding and range.
    'stdlib/std/crypto/chacha20_poly1305.slg' = 1
    'stdlib/std/crypto/hmac_sha384.slg' = 2
    'stdlib/std/crypto/p256.slg' = 3
    'stdlib/std/crypto/rsa.slg' = 6
    # DER ranges refer to the parsed certificate. Trust anchors are owned by the store.
    'stdlib/std/crypto/x509.slg' = 20
    # Pool membership, origin, pending writes, framing and decoder limits belong
    # to the HTTP state machines. Authority offsets refer to the checked head.
    'stdlib/std/net/http/body.slg' = @('BodyDecoder.failure')
    'stdlib/std/net/http/client.slg' = 28
    'stdlib/std/net/http/content.slg' = 5
    'stdlib/std/net/http/negotiated_server.slg' = @('Server.service', 'Server.http1', 'Server.http2')
    'stdlib/std/net/http/request.slg' = 3
    'stdlib/std/net/http/secure.slg' = 26
    'stdlib/std/net/http/secure_server.slg' = 38
    # Request identities are opaque, so that a caller cannot name a request that
    # it did not start. Streams, windows, header tables and frames in progress
    # follow the peer's frames.
    'stdlib/std/net/http/http2.slg' = @('RequestId.name', 'Server.link')
    'stdlib/std/net/http/http2/client.slg' = @('RequestId.name', 'Client.link', 'Client.authority')
    'stdlib/std/net/http/http2/connection.slg' = 16
    'stdlib/std/net/http/http2/core.slg' = 63
    'stdlib/std/net/http/http2/hpack.slg' = 8
    'stdlib/std/net/http/http3.slg' = 24
    'stdlib/std/net/http/http3/client.slg' = 32
    'stdlib/std/net/http/http3/exchange.slg' = 6
    'stdlib/std/net/http/http3/frame.slg' = 25
    'stdlib/std/net/http/http3/message.slg' = 21
    'stdlib/std/net/http/http3/qpack.slg' = @('Section.starts')
    'stdlib/std/compress.slg' = @('DecodeMeter.ratio', 'DecodeMeter.remaining')
    'stdlib/std/compress/brotli.slg' = @('Decoder.work')
    'stdlib/std/compress/brotli/command.slg' = @('Distances.fourth', 'Distances.third', 'Distances.second', 'Distances.last')
    'stdlib/std/compress/zstd.slg' = @('Decoder.seed', 'Decoder.work')
    'stdlib/std/net/http/response.slg' = @('ResponseWriter.includeConnectionUpgrade', 'ChunkedWriter.writer', 'ChunkedHead.head')
    'stdlib/std/net/http/server.slg' = @(
        'ChunkedStream.sender', 'ChunkedStream.remainingBytes', 'ChunkedStream.remainingChunks', 'ChunkedStream.line',
        'ResponseStream.request', 'ResponseStream.mode', 'ResponseStream.remainingBytes', 'Drain.deadline',
        'RequestBody.refusal', 'RequestBody.answered', 'RequestBody.awaitsContinue'
    )
    # The handshake owns the authenticated leaf, offers, transcript, framing
    # cursor and traffic secrets. Record protection advances its own sequence.
    'stdlib/std/net/tls/auth.slg' = 1
    'stdlib/std/net/tls/client.slg' = 28
    'stdlib/std/net/tls/framing.slg' = 7
    'stdlib/std/net/tls/hello.slg' = 4
    'stdlib/std/net/tls/key_share.slg' = 1
    'stdlib/std/net/tls/keys.slg' = 2
    'stdlib/std/net/tls/record.slg' = 5
    'stdlib/std/net/tls/server.slg' = 19
    # Unread and unsent octets, key updates and the end of the transport stay in order.
    'stdlib/std/net/tls/stream.slg' = 18
    # Decimal precision, scale and rounding must agree with the validated units.
    # Object schemas keep their checked field set and unknown-member policy.
    'stdlib/std/text/json.slg' = 6
    'stdlib/std/text/json/schema.slg' = 2
    # GZIP codec, encoder, framed decoder, and raw DEFLATE decoder fields are
    # validated streaming state; callers use checked factories and write/finish.
    'stdlib/std/compress/gzip.slg' = 54
    # ZIP codec limits plus affine stored/DEFLATE decoder and writer header,
    # payload, checksum, directory, phase, and failure state are mutated only by
    # checked instance construction, write, entry-finalization, and consuming finish.
    'stdlib/std/archive/zip.slg' = 52
    'stdlib/std/archive/zip/directory.slg' = @('Archive.bytes', 'Archive.members', 'Archive.ratio', 'Archive.wide')
    # Binary reader/writer order, cursor, ceiling, and produced count advance
    # only through checked factories and instance operations.
    'stdlib/std/encoding/binary.slg' = 5
    # Hash configuration, accumulators, byte counts, and buffered tails stay
    # hasher-owned behind write/checksum/reset operations.
    'stdlib/std/hash/crc32.slg' = 2
    'stdlib/std/hash/xxhash64.slg' = 9
    # Replay storage, scratch, cursor, and ceilings remain adapter-owned.
    'stdlib/std/io.slg' = 5
    # BufferQueue owns storage, cursor, watermarks, and pause state so its
    # bounded backpressure invariant cannot be fabricated by callers.
    'stdlib/std/io/async.slg' = 5
    # DiagnosticSession is an affine compiler-owned capability. Callers use
    # track, snapshot, and close rather than fabricating its opaque token.
    'stdlib/std/async/diagnostics.slg' = 1
    # File adapters encapsulate their affine handles and explicit positions.
    'stdlib/std/io/file.slg' = 4
    # AsyncStream is the sole affine owner of its completion reactor and next
    # operation identity; callers advance both only through consuming methods.
    'stdlib/std/io/socket.slg' = 2
    # The completion reactor token and completion-slot state stay private;
    # the socket runtime exclusively owns native identity and transitions.
    'stdlib/std/net/socket.slg' = 10
    # Clock identity, affine timer state, tick ownership, and fixed offsets
    # cannot be fabricated outside the validated clock constructors.
    'stdlib/std/time.slg' = 16
    # Logger filtering remains controlled by its constructor and instance API.
    'stdlib/std/log.slg' = 1
    # Original authority spelling is retained only by the validated URI parser.
    'stdlib/std/uri.slg' = 1
    # Path iteration retains its borrowed source, cursor, bounds, style, limits,
    # and parsed header; callers observe components only through instance APIs.
    'stdlib/std/path.slg' = 9
    # CSV reader/writer cursors, budgets, and format state are advanced only by
    # their checked instance APIs; callers receive public Field/Error values.
    'stdlib/std/text/csv.slg' = 13
    # Compiled text matchers retain borrowed source and validated work limits;
    # their representation is not a public construction or mutation surface.
    'stdlib/std/text/glob.slg' = 4
    'stdlib/std/text/regex.slg' = 9
    # Child owns the OS token and cached exit state. TimedWait exposes the
    # outcome and transfers the child only when intoChild consumes the result.
    'stdlib/sys/process.slg' = @(
        'ChildInput.writer', 'ChildOutput.reader', 'Collection.child',
        'Collector.output', 'Collector.error', 'Collector.child', 'Collector.reason',
        'Collector.stop', 'Collector.termination', 'Collector.drain', 'Collector.descendants',
        'Collector.standardOutput', 'Collector.standardError', 'Collector.policy', 'Collector.deadline',
        'Collector.scratch', 'Collector.remainingBytes', 'Collector.stopping', 'Collector.terminal', 'Collector.done',
        'Child.token', 'Child.processId', 'Child.completionState', 'Child.exitCode',
        'TimedWait.child'
    )
    # Cross-module method-owner fixtures construct and inspect state through methods.
    'examples/regression/fixtures/1501-method-owner-leaf.slg' = 1
    'examples/regression/fixtures/1501-method-owner-wrapper.slg' = 2
    'examples/regression/diagnostics/sample/opaque_value.slg' = 2
    'examples/regression/1392-selfhost-opaque-struct-ast.slg' = 1
    'examples/regression/1393-selfhost-opaque-struct-diagnostics.slg' = 1
    'examples/regression/diagnostics/opaque-struct-modifier-rejected.slg' = 1
    # Interpolation diagnostics intentionally use a public nominal receiver
    # with representation available only inside its defining module.
    'examples/regression/diagnostics/1904-direct-each-role-interpolation-nominal.slg' = 1
    'examples/regression/diagnostics/1908-interpolation-negate-nominal.slg' = 1
    'examples/regression/diagnostics/sample/interpolation_method_precedence.slg' = 1
    'examples/regression/diagnostics/sample/private_interpolation_method.slg' = 1
    # The qualified-call fixture deliberately exposes its embedded Path only
    # through fromText, normalizeConfined, and byteCount.
    'examples/regression/656-selfhost-qualified-move-when-ir.slg' = 2
}
$actualPrivateFields = [ordered]@{}
foreach ($file in Get-ChildItem -LiteralPath $sourceRoots -Recurse -File -Filter "*.slg") {
    $text = [System.IO.File]::ReadAllText($file.FullName)
    $fields = @(Get-PrivateStructField -Text $text)
    if ($fields.Count -eq 0) { continue }
    $relativePath = [System.IO.Path]::GetRelativePath($root, $file.FullName).Replace('\', '/')
    $actualPrivateFields[$relativePath] = $fields
}

$differences = foreach ($expected in $expectedPrivateFields.GetEnumerator()) {
    $fields = $actualPrivateFields[$expected.Key] ?? @()
    if ($expected.Value -is [int]) {
        if ($fields.Count -ne $expected.Value) {
            "$($expected.Key) expected $($expected.Value), found $($fields.Count) [$($fields -join ', ')]"
        }
    } else {
        foreach ($change in Compare-Object $expected.Value $fields -CaseSensitive) {
            "$($expected.Key) $($change.SideIndicator) $($change.InputObject)"
        }
    }
}
$differences = @($differences) + @(
    foreach ($file in $actualPrivateFields.GetEnumerator()) {
        if (-not $expectedPrivateFields.Contains($file.Key)) {
            "$($file.Key) unreviewed [$($file.Value -join ', ')]"
        }
    }
)
if ($differences.Count -ne 0) {
    throw "Private fields in public structs differ from the reviewed inventory (<= missing, => added):`n$($differences -join "`n")"
}

$privateFieldCount = ($actualPrivateFields.Values | ForEach-Object { $_.Count } | Measure-Object -Sum).Sum
Write-Host "[struct field migration] PASS $privateFieldCount reviewed private field(s), $($actualPrivateFields.Count) files, zero unreviewed compatibility changes."
