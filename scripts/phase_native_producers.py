"""Consume original exact-runner evidence and current receipts without execution."""
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import json
import shutil
import subprocess

from verification_observations import require
from source_phase_context import authority


INPUT_CHECK = r'''
$ErrorActionPreference = 'Stop'
$d = [Console]::In.ReadToEnd() | ConvertFrom-Json
. (Join-Path $d.root 'scripts/native-exact-fixture-receipt.ps1')
$common = Get-NativeExactWindowsCommonInputFingerprint -RepositoryRoot $d.root -CompilerPath $d.compiler -StdlibRoot (Join-Path $d.root 'stdlib') -LlvmRoot (Join-Path $d.root '.tools/llvm-22.1.8')
if ($common -cne $d.common) { throw 'ORIGINAL_NATIVE_COMMON_INPUT_CHANGED' }
foreach ($c in $d.cases) {
 $expectedRoot = Join-Path $d.root 'examples/regression/expected'
 foreach ($suffix in @('.sources.txt','.args.txt','.compiler.stderr.exact.txt')) {
  if (Test-Path -LiteralPath (Join-Path $expectedRoot ($c.id+$suffix))) { throw 'ORIGINAL_NATIVE_UNSUPPORTED_CASE_CONTRACT' }
 }
 $contracts = Get-NativeExactLlvmContracts -ExpectedRoot $expectedRoot -Fixture $c.id -CompilerIsManagedDll $false -CompilerSide '' -PhaseContractProvided $false
 $inputs = @((Join-Path $d.root ('examples/regression/'+$c.id+'.slg')),(Join-Path $expectedRoot ($c.id+'.stdout.txt'))) + @($contracts.InputPaths)
 $value = Get-NativeExactPerFixtureInputFingerprint -RepositoryRoot $d.root -CommonFingerprint $common -Fixture $c.id -Label $c.label -Platform windows -Distribution Ubuntu -Jobs 1 -ExpectedStdoutLength 0 -InputPath $inputs
 if ($value -cne $c.fingerprint) { throw ('ORIGINAL_NATIVE_CASE_INPUT_CHANGED:'+$c.id) }
}
[ordered]@{status='verified-current-original-native-inputs';completed=$d.cases.Count;common=$common} | ConvertTo-Json -Compress
'''


def qualified_inputs(review, source):
    """Keep JSON references in the repo; authenticate external build inputs separately."""
    pins = source['inputHashes']
    paths = {name: (review.root / name).resolve() for name in pins}
    external = {name: path for name, path in paths.items() if not path.is_relative_to(review.root)}
    if external:
        from verification_source_proof import current_build_inputs
        reference = review.manifest.get('selfhostActualBuild')
        require(isinstance(reference, dict), 'ORIGINAL_NATIVE_EXTERNAL_INPUT_AUTHORITY_MISSING')
        birth = review.linked(reference)
        compiler = review.manifest['compilerBinaries']['selfhost']
        require(birth.get('generatedOutputHashes', {}).get(str(review.local(compiler['path'])), '').upper()
                == compiler['sha256'].upper(), 'ORIGINAL_NATIVE_EXTERNAL_INPUT_PRODUCT_CHANGED')
        current_build_inputs(review.root, birth)
        for name in external:
            require(Path(name).is_absolute()
                    and birth['inputHashesStart'].get(name, '').upper() == pins[name].upper(),
                    'ORIGINAL_NATIVE_EXTERNAL_INPUT_NOT_IN_BIRTH')
    for name, path in paths.items():
        require(review.hashes.hash(path) == pins[name], 'ORIGINAL_NATIVE_INPUT_CHANGED')


def current_whole_native_cases(review, qualification, whole, batch, compiler):
    """Read the current whole-run format directly, without a copied audit."""
    native = whole.get('selfhost', {})
    cases = native.get('cases', [])
    require(whole.get('status') == 'current-whole405-paired-qualified'
            and whole.get('completed') == whole.get('total') == 810
            and whole.get('actualCaseProcessesPassedAndStopped') is True
            and whole.get('currentInputsStable') is True
            and whole.get('originalCriteriaUnchanged') is True
            and whole.get('claimsGoalComplete') is False
            and all(type(whole.get(k)) is int and whole[k] == 0 for k in
                    ('sourcePhaseCredit', 'stageCredit', 'frozen2708Credit', 'stdlibCredit'))
            and native.get('batch') == qualification['basis']['batch']
            and native.get('completed') == native.get('total') == len(cases) == 405,
            'ORIGINAL_NATIVE_CURRENT_WHOLE_SCOPE')
    workflow = review.linked(whole['workflow'])
    admission = review.linked(whole['admission'])
    require(workflow.get('status') == 'completed'
            and [s.get('id') for s in workflow.get('stages', [])] == ['act', 'verify']
            and all(s.get('status') == 'completed' for s in workflow['stages'])
            and admission.get('status') == 'final-whole405-admitted-after-current-focused-units'
            and admission.get('claimsGoalComplete') is False
            and admission.get('oraclesEditedByThisRun') is False
            and admission.get('originalCaseOrderUnchanged') is True
            and isinstance(admission.get('currentSourceHashes'), dict)
            and bool(admission['currentSourceHashes'])
            and review.local(admission['compilerBinaries']['selfhost']) == review.local(compiler['path'])
            and admission['compilerHashes']['selfhost'] == compiler['sha256']
            and admission['caseBudgetMilliseconds'] == 180000
            and admission['wholeFixturePlan'] == batch['phaseFixturePlan'],
            'ORIGINAL_NATIVE_CURRENT_WHOLE_AUTHORITY')
    qualified_inputs(review, {'inputHashes': admission['currentSourceHashes']})
    require(batch.get('state') == 'passed'
            and batch.get('completed') == batch.get('passed') == batch.get('total') == 405
            and batch.get('failed') == batch.get('missing') == 0
            and batch.get('compilerSha256') == compiler['sha256']
            and len(batch.get('results', [])) == len(set(batch['phaseFixturePlan'])) == 405
            and sorted(r['Fixture'] for r in batch['results']) == sorted(batch['phaseFixturePlan'])
            and all(r['Success'] is True and not r['Error'] for r in batch['results'])
            and len({c['id'] for c in cases}) == 405
            and {c['id'] for c in cases} == set(batch['phaseFixturePlan'])
            and all(type(c['compilerJobs']) is int and c['compilerJobs'] > 0 for c in cases),
            'ORIGINAL_NATIVE_CURRENT_WHOLE_MEMBERSHIP')
    identities = [(str(review.local(c['caseExecution']['path'])), c['caseExecution']['sha256'])
                  for c in cases]
    require(len(set(identities)) == 405, 'ORIGINAL_NATIVE_CURRENT_WHOLE_DUPLICATE_PROCESS')
    original = review.linked(qualification['basis']['currentInputCheck'])
    parameters = review.linked(qualification['basis']['originalNativeParameters'])
    require(original.get('status') == 'current-native-positive6-fingerprints-confirmed'
            and original.get('completed') == original.get('total') == len(original.get('cases', [])) == 6
            and [c['id'] for c in original['cases']] == parameters['Fixture']
            and original.get('claimsPhaseComplete') is False,
            'ORIGINAL_NATIVE_CURRENT_ORIGINAL_SCOPE')
    selected = [c for c in cases if c['id'] in parameters['Fixture']]
    require(len(selected) == 6 and all(c['compilerJobs'] == 1 for c in selected),
            'ORIGINAL_NATIVE_CURRENT_ORIGINAL_PROFILE')
    for case in original['cases']:
        require(bool(case.get('inputHashes')), 'ORIGINAL_NATIVE_CURRENT_ORIGINAL_INPUTS_MISSING')
        for name, digest in case['inputHashes'].items():
            require(review.hashes.hash(review.local(name)) == digest,
                    'ORIGINAL_NATIVE_CURRENT_ORIGINAL_INPUT_CHANGED')
    return cases


def current_windows_exact_cases(review, qualification, whole, batch, compiler):
    """Bind selected original cases to the current Windows whole-pair receipts."""
    require(whole.get('platform') == 'windows-x64'
            and whole.get('completed') == whole.get('total') == 810
            and whole.get('managedCompleted') == whole.get('nativeCompleted') == whole.get('casesPerSide') == 405
            and all(type(whole.get(k)) is int and whole[k] == 0 for k in
                    ('sourcePhaseCredit', 'frozenCredit', 'stageCredit'))
            and whole.get('nativeWholeBatch') == qualification['basis']['batch'], 'ORIGINAL_NATIVE_CURRENT_WHOLE_SCOPE')
    for key, side in (('currentManaged', 'managed'), ('currentNative', 'selfhost')):
        review.compiler_reference(whole[key], side)
    require(batch.get('state') == 'passed' and batch.get('completed') == batch.get('passed') == batch.get('total') == 405
            and batch.get('failed') == batch.get('missing') == 0 and batch.get('compilerSha256') == compiler['sha256'],
            'ORIGINAL_NATIVE_CURRENT_WHOLE_MEMBERSHIP')
    catalog = whole['caseIds']
    receipts, batch_catalog = whole['nativeCompletedCaseRecords'], batch['phaseFixturePlan']
    results = batch['results']
    require(len(receipts) == len(results) == len(catalog) == len(batch_catalog) == len(set(catalog)) == 405
            and [r['case'] for r in receipts] == catalog and set(batch_catalog) == set(catalog)
            and {r['Fixture'] for r in results} == set(catalog)
            and all(r['Success'] is True and not r['Error'] for r in results), 'ORIGINAL_NATIVE_CURRENT_WHOLE_MEMBERSHIP')
    require(len({review.local(r['process']['path']) for r in receipts}) == 405,
            'ORIGINAL_NATIVE_CURRENT_WHOLE_DUPLICATE_PROCESS')
    selected = {r['id']: r for r in qualification['records']}
    original = review.linked(qualification['basis']['currentInputCheck'])
    require(original.get('status') == 'current-native-positive6-fingerprints-confirmed'
            and original.get('completed') == original.get('total') == len(original['cases']) == 6
            and {r['id'] for r in original['cases']} == set(selected)
            and original.get('claimsPhaseComplete') is False, 'ORIGINAL_NATIVE_CURRENT_ORIGINAL_SCOPE')
    for case in original['cases']:
        require(bool(case.get('inputHashes')), 'ORIGINAL_NATIVE_CURRENT_ORIGINAL_INPUTS_MISSING')
        for name, digest in case['inputHashes'].items():
            require(review.hashes.hash(review.local(name)) == digest, 'ORIGINAL_NATIVE_CURRENT_ORIGINAL_INPUT_CHANGED')
    cases = []
    for row in receipts:
        if row['case'] not in selected:
            continue
        result = selected[row['case']]
        require(row['process'] == result['process'] and row['inputRecord'] == result['inputReceipt']
                and row['productRecord'] == result['outputReceipt'], 'ORIGINAL_NATIVE_REUSE_MEMBERSHIP')
        path = review.local(row['inputRecord']['path'])
        require(review.hashes.hash(path) == row['inputRecord']['sha256'], 'ORIGINAL_NATIVE_INPUT_RECEIPT_CHANGED')
        cases.append({'id': row['case'], 'caseExecution': row['process'],
                      'inputFingerprint': path.read_text().strip()})
    require(len(cases) == len(selected) == 6, 'ORIGINAL_NATIVE_REUSE_CASE_SCOPE')
    return cases


def current_native_batch(review, saved, compiler):
    """Admit the original exact cases executed as their own current batch."""
    storage = saved['status'] == 'verified-original-native-exact-producer-observations'
    count = 7 if storage else 6
    original = review.linked(saved['qualification'])
    source = review.linked(saved['currentExactBatch'])
    plan = review.linked(saved['nativePlan'])
    batch = review.linked(saved['batch'])
    sdk = review.verify_proof(saved['currentSdk'])
    old_sdk = review.linked(plan['currentSdk'])
    comparison = review.linked(plan['sourceComparison'])
    if storage:
        if sdk['status'] == 'verified-current-original-sdk-storage':
            sdk_record = sdk['originalProjection']['proofs'][0]['currentExecutionRecord']
            require(old_sdk['projectionProof'] == saved['currentSdk']
                    and sdk['completedCases'] == sdk['totalCases'] == 10,
                    'ORIGINAL_NATIVE_CURRENT_PREPARATION')
        else:
            require(sdk['status'] == 'verified-original-sdk-simple-observations'
                    and sdk['completed'] == sdk['total'] == 10, 'ORIGINAL_NATIVE_CURRENT_PREPARATION')
            sdk_record = sdk['record']
        require(sdk_record == old_sdk['record'] and original['record'] == saved['record'],
                'ORIGINAL_NATIVE_CURRENT_PREPARATION')
        historical = review.linked(saved['record'])
        scope = review.local(plan['originalScope']['path']), plan['originalScope']['sha256']
        require(scope == (review.local(saved['record']['path']), saved['record']['sha256'])
                and historical['status'] == 'passed' and historical['inputsStable'] is True
                and historical['processesStopped'] is True
                and historical['completed'] == historical['total'] == len(historical['cases']) == count
                and all(case['passed'] is True and case['buildExit'] == case['runExit'] == 0
                        for case in historical['cases']), 'ORIGINAL_NATIVE_CURRENT_ORIGINAL_SCOPE')
        original_cases = original['cases']
        sdk_plan = review.linked(old_sdk['originalInputPlan'])
        plan_status = 'exact-original-storage-positive7-inputs-verified'
    else:
        require(sdk['status'] == 'verified-original-recursive-sdk13-observations'
                and old_sdk['record'] == review.linked(sdk['currentProof'])['record']
                and plan['originalScope'] == saved['qualification'], 'ORIGINAL_NATIVE_CURRENT_PREPARATION')
        original_cases = original['records']
        sdk_plan = review.linked(sdk['inputPlan'])
        plan_status = 'original-native-6-inputs-and-source-decisions-verified'
    require(comparison['status'] == 'compared-before-slg-edit'
            and original['status'] == saved['status']
            and original['completed'] == original['total'] == saved['completed'] == saved['total'] == count
            and source['status'] == 'passed' and source['inputsStable'] is True
            and source['processesStopped'] is True and source['originalScope'] == plan['originalScope']
            and source['currentSdk'] == plan['currentSdk'] and source['sourceComparison'] == plan['sourceComparison']
            and source['compiler'] == plan['compiler']
            and plan['status'] == plan_status and plan['target'] == 'windows-x64'
            and plan['originalCompilerJobs'] == 1 and plan['originalTimeoutMilliseconds'] == 180000,
            'ORIGINAL_NATIVE_CURRENT_EXACT_BATCH')
    review.compiler_reference(source['compiler'], 'selfhost')
    require(batch['state'] == 'passed' and batch['compilerSha256'] == compiler['sha256']
            and batch['completed'] == batch['passed'] == batch['total'] == source['completed'] == source['total'] == count
            and batch['failed'] == batch['missing'] == 0 and len(batch['results']) == count
            and all(r['Success'] is True and not r['Error'] for r in batch['results']),
            'ORIGINAL_NATIVE_BATCH_SCOPE')
    required = [r['id'] for r in original_cases]
    require(len(set(required)) == count and [r['id'] for r in plan['cases']] == required
            and [r['id'] for r in source['cases']] == [r['id'] for r in saved['records']]
            == batch['phaseFixturePlan'] == required
            and {r['Fixture'] for r in batch['results']} == set(required),
            'ORIGINAL_NATIVE_CURRENT_ORIGINAL_SCOPE')
    pins = source['inputHashes']
    for key in ('nativePlan', 'batch'):
        ref = saved[key]
        require(pins.get(str(review.local(ref['path']))) == ref['sha256'], 'ORIGINAL_NATIVE_CURRENT_RECORD_PIN')
    for name, digest in pins.items():
        require(review.hashes.hash(review.local(name)) == digest, 'ORIGINAL_NATIVE_INPUT_CHANGED')
    sdk_cases = {case['id']: case for case in sdk_plan['cases']}
    for case, actual, expected in zip(plan['cases'], source['cases'], saved['records'], strict=True):
        require(actual['status'] == 'passed' and actual['passed'] is True
                and actual['execution'] == expected['process'] and actual['outputReceipt'] == expected['outputReceipt']
                and actual['fingerprint'] == expected['inputFingerprint']
                and all(actual[k] == case[k] == sdk_cases[case['id']][k] for k in ('source', 'expected')),
                'ORIGINAL_NATIVE_CURRENT_EXACT_CASE')
        if storage:
            before = next(r['caseRecord'] for r in original_cases if r['id'] == case['id'])
            process = case['originalProcess']
            require(review.local(before['path']) == review.local(process['path'])
                    and before['sha256'] == process['sha256'], 'ORIGINAL_NATIVE_CURRENT_ORIGINAL_SCOPE')
            for field in ('source', 'expected'):
                path = review.local(case[field]['path'])
                prior = review.local(review.root / path.relative_to(review.source_root))
                require(review.hashes.hash(prior) == historical['inputHashes'].get(str(prior))
                        and prior.read_bytes().replace(b'\r\n', b'\n') == path.read_bytes().replace(b'\r\n', b'\n'),
                        'ORIGINAL_NATIVE_CURRENT_ORIGINAL_INPUT_CHANGED')
        else:
            require(all(case[k] == sdk_cases[case['id']][k] for k in ('originalSource', 'originalExpected')),
                    'ORIGINAL_NATIVE_CURRENT_ORIGINAL_INPUT_CHANGED')
        for key in ('process', 'inputRecord', 'outputReceipt', 'currentInspectedStdout', 'currentInspectedStderr'):
            ref = expected[key]
            require(pins.get(str(review.local(ref['path']))) == ref['sha256'], 'ORIGINAL_NATIVE_CURRENT_RECORD_PIN')
    return source


def native_producer(review, saved):
    current_batch = 'currentExactBatch' in saved
    root, hashes = (review.source_root if current_batch else review.root), review.hashes
    exact_producer = saved.get('status') == 'verified-original-native-exact-producer-observations'
    wrapper = exact_producer and not current_batch
    require(exact_producer or saved.get('status') == 'verified-original-native6-reuse-scope',
            'ORIGINAL_NATIVE_UNSUPPORTED_PRODUCER')
    compiler = review.manifest['compilerBinaries']['selfhost']
    compiler_path = review.local(review.source_root / compiler['path'])
    require(hashes.hash(compiler_path) == compiler['sha256'], 'ORIGINAL_NATIVE_COMPILER_CHANGED')
    cleanup = None
    if current_batch:
        source = current_native_batch(review, saved, compiler)
        rows = saved['records']
        cleanup = saved['cleanup']
        for reference in cleanup.values():
            review.linked(reference)
    elif wrapper:
        source = review.linked(saved['record'])
        require(source['status'] == 'passed' and source['inputsStable'] is True
                and source['processesStopped'] is True and source['inputHashes'] == source['inputSha256']
                and source['completed'] == source['total'] == len(source['cases']) == 7
                and all(r['status'] == 'passed' and r['passed'] is True
                        and r['buildExit'] == r['runExit'] == 0 for r in source['cases']),
                'ORIGINAL_NATIVE_WRAPPER_SCOPE')
        qualified_inputs(review, source)
        parent = review.linked(saved['originalParent'])
        require(parent['status'] == 'passed' and parent['inputsStable'] is True
                and parent['processesStopped'] is True
                and review.local(parent['sourceQualification']['path']) == review.local(saved['record']['path'])
                and parent['sourceQualification']['sha256'] == saved['record']['sha256'],
                'ORIGINAL_NATIVE_PARENT_SCOPE')
        cleanup = saved['cleanup']
        for reference in cleanup.values():
            review.linked(reference)
        batch = review.linked(saved['batch'])
        require(batch['state'] == 'passed' and batch['completed'] == batch['passed'] == batch['total'] == 7
                and batch['failed'] == batch['missing'] == 0 and batch['compilerSha256'] == compiler['sha256'],
                'ORIGINAL_NATIVE_BATCH_SCOPE')
        rows = saved['cases']
        require([r['id'] for r in rows] == [r['id'] for r in source['cases']] == batch['phaseFixturePlan'],
                'ORIGINAL_NATIVE_CASE_SCOPE')
    else:
        qualification = review.linked(saved['qualification'])
        require(qualification['status'] == 'qualified-focused-reuse-of-current-native-positive6'
                and qualification['completed'] == qualification['total'] == len(qualification['records']) == 6,
                'ORIGINAL_NATIVE_REUSE_SCOPE')
        basis = {name: review.linked(ref) for name, ref in qualification['basis'].items()}
        whole, batch = basis['wholeQualification'], basis['batch']
        current_whole = whole.get('status') in ('current-whole405-paired-qualified', 'current-windows-whole-pair-passed')
        if whole.get('status') == 'current-windows-whole-pair-passed':
            current_cases = current_windows_exact_cases(review, qualification, whole, batch, compiler)
        elif current_whole:
            current_cases = current_whole_native_cases(review, qualification, whole, batch, compiler)
        else:
            require(whole.get('status') == 'current-selected-products-whole405-paired-qualified',
                    'ORIGINAL_NATIVE_WHOLE_SCOPE')
            audit = next(r for r in basis['outputReceiptAudit']['rows'] if r['side'] == 'selfhost')
            require(whole['status'] == 'current-selected-products-whole405-paired-qualified'
                and whole['completed'] == whole['total'] == whole['actualCaseProcessesPassedAndStopped'] == 810
                and whole['rows']['selfhost']['batch'] == qualification['basis']['batch']
                and whole['outputReceiptAudit'] == qualification['basis']['outputReceiptAudit']
                and whole['rows']['selfhost']['completed'] == whole['rows']['selfhost']['total'] == 405
                and batch['state'] == 'passed' and batch['completed'] == batch['passed'] == batch['total'] == 405
                and batch['failed'] == batch['missing'] == 0 and batch['compilerSha256'] == compiler['sha256']
                and len(batch['results']) == len(set(batch['phaseFixturePlan'])) == len(batch['phaseFixturePlan']) == 405
                and sorted(r['Fixture'] for r in batch['results']) == sorted(batch['phaseFixturePlan'])
                and batch['phaseFixturePlan'] == whole['wholeFixturePlan']
                and all(r['Success'] is True and not r['Error'] for r in batch['results'])
                and audit['completed'] == audit['total'] == len(audit['cases']) == 405,
                    'ORIGINAL_NATIVE_WHOLE_SCOPE')
        require(basis['originalNativeParameters']['Jobs'] == 1
                and basis['originalNativeParameters']['TimeoutMilliseconds'] == 180000,
                'ORIGINAL_NATIVE_ORIGINAL_PROFILE')
        rows = saved['records']
        require([r['id'] for r in rows] == basis['originalNativeParameters']['Fixture'],
                'ORIGINAL_NATIVE_REUSE_CASE_SCOPE')
    payload = {'root': str(root), 'compiler': str(compiler_path), 'common': None, 'cases': []}
    for row in rows:
        name = row['id']
        process_ref = row['caseRecord'] if wrapper else row['process']
        process = review.linked(process_ref)
        require(process['status'] == 'passed' and process['exit'] == 0 and process['failure'] is None
                and process['processesStopped'] is True and type(process['pid']) is int and process['pid'] > 0,
                'ORIGINAL_NATIVE_PROCESS_CLOSURE')
        start, finish = (datetime.fromisoformat(process[k]) for k in ('startedAtUtc', 'finishedAtUtc'))
        require(start.tzinfo is not None and finish.tzinfo is not None
                and 0 <= (finish-start).total_seconds() <= 180, 'ORIGINAL_NATIVE_CASE_BUDGET')
        command = process['command']
        require(len(command[4:]) % 2 == 0 and Path(command[0]).name.lower() == 'pwsh.exe',
                'ORIGINAL_NATIVE_HOST_RECIPE')
        args = dict(zip(command[4::2], command[5::2]))
        label = args.get('-Label')
        expected_keys = ['-Compiler', '-Label', '-Fixture', '-Platform', '-Distribution', '-LlvmRoot',
            '-StdlibRoot', '-RepositoryRoot', '-OutputDirectory', '-Jobs', '-TimeoutMilliseconds',
            '-CommonInputFingerprint', '-CancellationRequestPath', '-CancellationRunId',
            '-CancellationAcknowledgementPath', '-PhaseExecutionContract', '-CompilerSide']
        require(command[1:4] == ['-NoProfile', '-File', str(root/'scripts/verify-native-exact-fixture.ps1')]
                and list(args) == expected_keys and len(args)*2 == len(command[4:])
                and args['-Compiler'] == payload['compiler'] and args['-Fixture'] == name
                and args['-Platform'] == 'windows' and args['-Distribution'] == 'Ubuntu'
                and args['-Jobs'] == '1' and args['-TimeoutMilliseconds'] == '180000'
                and args['-RepositoryRoot'] == str(root) and args['-StdlibRoot'] == str(root/'stdlib')
                and args['-LlvmRoot'] == str(root/'.tools/llvm-22.1.8')
                and all(args[k] == '' for k in expected_keys[12:]), 'ORIGINAL_NATIVE_COMMAND_CHANGED')
        base = review.local(args['-OutputDirectory'])
        require(label == ('current-storage-positive7' if wrapper else 'selfhost'), 'ORIGINAL_NATIVE_LABEL')
        executable = base/(label+'-exact-'+name+'.exe')
        output_ref = row['outputReceipt']
        require(review.local(output_ref['path']) == Path(str(executable)+'.outputs.sha256'),
                'ORIGINAL_NATIVE_PRODUCT_PATH')
        review.linked(process_ref)
        require(hashes.hash(review.local(output_ref['path'])) == output_ref['sha256'],
                'ORIGINAL_NATIVE_OUTPUT_RECEIPT_CHANGED')
        outputs = dict(line.split() for line in Path(str(executable)+'.outputs.sha256').read_text().splitlines())
        require(set(outputs) == {'llvm', 'bitcode', 'executable'}, 'ORIGINAL_NATIVE_PRODUCT_SET')
        for kind, suffix in (('llvm', '.ll'), ('bitcode', '.bc'), ('executable', '')):
            path = Path(str(executable)+suffix)
            authority.validate_fixture_binary(root, {'path': str(path), 'sha256': outputs[kind]}, cleanup)
            if path.exists():
                require(hashes.hash(path) == outputs[kind], 'ORIGINAL_NATIVE_LIVE_PRODUCT_CHANGED')
        receipt = Path(str(executable)+'.inputs.sha256')
        fingerprint = receipt.read_text().strip()
        hashes.hash(receipt)
        if current_batch:
            require(review.local(row['inputRecord']['path']) == receipt and row['inputFingerprint'] == fingerprint
                    and hashes.hash(receipt) == row['inputRecord']['sha256'], 'ORIGINAL_NATIVE_INPUT_RECEIPT_CHANGED')
        elif wrapper:
            require(source['inputHashes'].get(str(receipt)) == hashes.hash(receipt),
                    'ORIGINAL_NATIVE_INPUT_RECEIPT_CHANGED')
        else:
            original_row = next(r for r in qualification['records'] if r['id'] == name)
            require(original_row['process'] == process_ref and original_row['outputReceipt'] == output_ref
                    and original_row['inputFingerprint'] == fingerprint
                    and review.local(original_row['inputReceipt']['path']) == receipt
                    and hashes.hash(receipt) == original_row['inputReceipt']['sha256'],
                    'ORIGINAL_NATIVE_REUSE_MEMBERSHIP')
            if current_whole:
                matches = [c for c in current_cases if c['id'] == name]
                require(len(matches) == 1 and matches[0]['caseExecution'] == process_ref
                        and matches[0]['inputFingerprint'] == fingerprint,
                        'ORIGINAL_NATIVE_REUSE_MEMBERSHIP')
            else:
                require(
                    any(review.local(r['path']) == review.local(process_ref['path'])
                            and r['sha256'] == process_ref['sha256'] for r in whole['rows']['selfhost']['processRecords'])
                    and any(r['Fixture'] == name and r['Success'] is True for r in batch['results'])
                    and any(r['id'] == name and r['inputFingerprint'] == fingerprint
                            and Path(r['outputReceipt']) == review.local(output_ref['path']) for r in audit['cases']),
                        'ORIGINAL_NATIVE_REUSE_MEMBERSHIP')
        if payload['common'] is None:
            payload['common'] = args['-CommonInputFingerprint']
        require(payload['common'] == args['-CommonInputFingerprint'], 'ORIGINAL_NATIVE_COMMON_SCOPE')
        for stream in ('Stdout', 'Stderr'):
            reference = row['currentInspected'+stream]
            path = review.local(reference['path'])
            require(path == Path(process[stream.lower()+'Path']) and hashes.hash(path) == reference['sha256'],
                    'ORIGINAL_NATIVE_INSPECTED_STREAM_CHANGED')
        require(Path(process['stderrPath']).read_bytes() == b''
                and ('[native exact] PASS '+label+' windows '+name+
                     ' direct closure, LLVM contracts, assembly, and execution.') in Path(process['stdoutPath']).read_text(),
                'ORIGINAL_NATIVE_PRODUCER_ORACLE')
        payload['cases'].append({'id': name, 'label': label, 'fingerprint': fingerprint})
    host = shutil.which('pwsh')
    require(host is not None, 'ORIGINAL_NATIVE_RECEIPT_TOOL_MISSING')
    checked = subprocess.run([host, '-NoProfile', '-Command', INPUT_CHECK], input=json.dumps(payload),
                             capture_output=True, encoding='utf-8', timeout=60, check=False)
    require(checked.returncode == 0 and not checked.stderr, 'ORIGINAL_NATIVE_CURRENT_RECEIPT_CHECK_FAILED: '+checked.stderr)
    result = json.loads(checked.stdout)
    require(result['status'] == 'verified-current-original-native-inputs'
            and result['completed'] == len(rows) and result['common'] == payload['common'],
            'ORIGINAL_NATIVE_CURRENT_RECEIPT_SCOPE')
    return saved


def _symbol_products(prefix, hashes):
    """Match one closed, single-side run in either supported paired-runner layout."""
    # The isolated runner moves the compiler's outputs into run-0. The separate
    # assembler still writes the bitcode next to the four process records.
    bitcode = Path(str(prefix) + '.bc')
    products = {name for name in hashes if name.endswith(('.exe', '.ll', '.bc'))}
    for directory in (prefix.parent / 'run-0', prefix.parent):
        executable = directory / (prefix.name + '.exe')
        llvm = Path(str(executable) + '.ll')
        if products == {str(executable), str(llvm), str(bitcode)}:
            return executable, llvm, bitcode
    raise ValueError('VERIFICATION_OBSERVATION_ORIGINAL_SYMBOL_PRODUCT_SET')


def function_symbol_observation(review, saved):
    """Read the closed 2838 recipe and its original runtime contract."""
    old = review.linked(saved['originalRecord'])
    original_contract = review.linked(saved['originalContract'])
    original_path = review.local(saved['originalContract']['path'])
    require(old['status'] == 'passed' and old['inputsStable'] is True and old['processesStopped'] is True
            and old['completed'] == old['total'] == len(old['cases']) == len(original_contract['cases']) == 1
            and old['inputHashes'].get(str(original_path)) == saved['originalContract']['sha256'],
            'ORIGINAL_SYMBOL_ORIGINAL_RECORD')
    old_case, = original_contract['cases']
    verdict, = old['cases']
    require(old_case['id'] == verdict['id'] == 'canonical2838' and verdict['passed'] is True
            and old_case['exit'] == verdict['buildExit'] == verdict['runExit'] == 0
            and verdict['buildStderr'] == old_case['stderr']
            and verdict['runStdout'] == old_case['stdout'] and verdict['runStderr'] == '',
            'ORIGINAL_SYMBOL_ORACLE')
    current = review.linked(saved['currentRecord'])
    root = review.source_root
    side = 'managed' if old['mode'] == 'managed' else 'selfhost'
    require(old['mode'] in ('managed', 'paired') and current['status'] == 'passed' and current['failure'] is None
            and current['inputStable'] is current['inputsStable'] is current['processesStopped'] is True
            and current['completed'] == current['total'] == len(current['runs']) == 1
            and current['compilerSides'] == [side] and current['jobs'] == original_contract['harnessBuildJobs'] == 1
            and current['timeoutMilliseconds'] <= verdict['wholeCaseBudgetSeconds'] * 1000,
            'ORIGINAL_SYMBOL_CURRENT_RECORD')
    pins = current['inputHashesStart']
    require(pins == current['inputHashesEnd'], 'ORIGINAL_SYMBOL_INPUT_CHANGED')
    for name, digest in pins.items():
        require(review.hashes.hash(review.local(name)) == digest, 'ORIGINAL_SYMBOL_INPUT_CHANGED')
    expected = review.manifest['compilerBinaries'][side]
    compiler = review.local(root / expected['path'])
    review.compiler_reference({'path': str(compiler), 'sha256': pins.get(str(compiler), '')}, side)
    sources = [old_case['source'], *old_case['additionalSources']]
    for name in original_contract['runtimeInputFiles']:
        before, after = (review.local(base / name) for base in (review.root, root))
        require(review.hashes.hash(before) == old['inputHashes'].get(str(before))
                and review.hashes.hash(after) == pins.get(str(after))
                and before.read_bytes().replace(b'\r\n', b'\n') == after.read_bytes().replace(b'\r\n', b'\n'),
                'ORIGINAL_SYMBOL_FIXTURE_CHANGED')
    require(all(name in original_contract['runtimeInputFiles'] for name in sources), 'ORIGINAL_SYMBOL_SOURCE_SCOPE')
    row, = current['runs']
    case_name = Path(sources[0]).stem
    require(case_name == row['fixture'] and row['compiler'] == side and row['compilerSha256'] == expected['sha256']
            and row['sourceSha256'] == pins[str(root / sources[0])]
            and row['expectedCompilerStderr'] == row['actualCompilerStderr'] == old_case['stderr']
            and row['runtimeStdout'].rstrip('\n') == old_case['stdout'] and row['runtimeStderr'] == ''
            and row['stdoutSha256'] == sha256(row['runtimeStdout'].encode()).hexdigest().upper()
            and row['buildExit'] == row['nativeExit'] == row['llvmAsExit'] == row['directCallExit'] == 0
            and 0 <= row['caseElapsedMilliseconds'] <= row['caseBudgetMilliseconds'] == current['timeoutMilliseconds'],
            'ORIGINAL_SYMBOL_CURRENT_ORACLE')
    folder = review.local(saved['currentRecord']['path']).parent
    prefix = folder / f'{case_name}.{side}'
    exe, llvm, bitcode = _symbol_products(prefix, current['generatedOutputHashes'])
    for artifact in (exe, llvm, bitcode):
        authority.validate_fixture_binary(root, {'path': str(artifact),
            'sha256': current['generatedOutputHashes'][str(artifact)]}, saved['cleanup'])
    llvm_tools = root / '.tools/llvm-22.1.8'
    build = (['dotnet', str(compiler)] if side == 'managed' else [str(compiler)])
    build += ['build', *[str(root / name) for name in sources], '-o', str(exe), '--target', 'windows-x64',
              '--llvm', str(llvm_tools), '-O1', '--jobs', '1', '--keep-temps']
    if side == 'selfhost':
        build += ['--stdlib', str(root / 'stdlib')]
    commands = {
        'build': build,
        'as': [str(llvm_tools / 'bin/llvm-as.exe'), str(llvm), '-o', str(bitcode)],
        'closure': ['pwsh', '-NoProfile', '-File', str(root / 'scripts/verify-llvm-direct-call-closure.ps1'),
                    '-LlvmPath', str(llvm)],
        'native': [str(exe)],
    }
    executions = saved['executions']
    require(set(executions) == set(commands), 'ORIGINAL_SYMBOL_EXECUTION_SCOPE')
    end = None
    for name, command in commands.items():
        entry = executions[name]
        process = review.linked(entry['process'])
        require(review.local(entry['process']['path']) == Path(f'{prefix}.{name}.execution.json')
                and process['status'] == 'passed' and process['exit'] == 0 and process['failure'] is None
                and process['processesStopped'] is True and process['command'] == command,
                'ORIGINAL_SYMBOL_EXECUTION_CHANGED')
        start, finish = (datetime.fromisoformat(process[key]) for key in ('startedAtUtc', 'finishedAtUtc'))
        require(start.tzinfo is not None and finish.tzinfo is not None and finish >= start
                and (end is None or start >= end), 'ORIGINAL_SYMBOL_EXECUTION_ORDER')
        end = finish
        streams = {}
        for stream in ('stdout', 'stderr'):
            ref = entry[stream]
            path = review.local(ref['path'])
            require(path.is_relative_to(folder) and path == Path(process[stream + 'Path'])
                    and review.hashes.hash(path) == ref['sha256'], 'ORIGINAL_SYMBOL_STREAM_CHANGED')
            streams[stream] = path.read_text(encoding='utf-8-sig')
        require(streams['stderr'].rstrip('\n') == (old_case['stderr'] if name == 'build' else ''),
                'ORIGINAL_SYMBOL_DIAGNOSTIC_CHANGED')
        if name == 'native':
            require(streams['stdout'] == row['runtimeStdout'], 'ORIGINAL_SYMBOL_CURRENT_ORACLE')
        if name == 'closure':
            require(streams['stdout'].strip() == f'[LLVM direct-call closure] PASS {llvm}',
                    'ORIGINAL_SYMBOL_CLOSURE_CHANGED')
    require(saved['completed'] == saved['total'] == 1, 'ORIGINAL_SYMBOL_SCOPE')
    return saved
