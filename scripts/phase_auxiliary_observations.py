"""Original supplemental LLVM, SDK and exact-alias scope consumers."""
from pathlib import Path

from verification_observations import require
from source_phase_context import authority


def _retired_llvm_inputs(review, root, producer):
    """A paired producer pins the compiler check through its exact native build."""
    from phase_compiler_preflight import projection_preflight
    guard = projection_preflight(review, root)
    build = review.linked(review.manifest['buildViews']['selfhost'])['actualBuildRecord']
    binary = review.manifest['compilerBinaries']['selfhost']
    pins = producer['inputHashes']
    require(all(pins.get(str(review.local(ref['path']))) == ref['sha256'] for ref in (build, binary)),
            'ORIGINAL_PHASE_LLVM_BUILD_BINDING')
    name = str(guard.current)
    require(pins.get(name) == guard.previous, 'ORIGINAL_PHASE_LLVM_PREFLIGHT_PIN')
    return {name: {'path': str(guard.original), 'sha256': guard.previous}}


def current_llvm_product(review, binding, runtime, record, original_reference):
    """Bind existing assertion facts to a selected producer's exact LLVM bytes."""
    require(binding['originalProof'] == original_reference, 'ORIGINAL_PHASE_LLVM_ORIGINAL_BINDING')
    original = review.linked(original_reference)
    require(original.get('status') == 'passed' and original.get('failure') is None
            and original.get('completed') == original.get('total') == 1
            and original.get('inputsStable') is True
            and original.get('inputHashes') == original.get('inputHashesEnd')
            and record['fixture'] == original['fixture']
            and record['target'] == original['target'] == 'windows-x64'
            and record['criterion'] == original['criterion'] == 'common-original-llvm'
            and record['assertionStates'] == original['assertionStates']
            and record['assertions'] == original['assertions'], 'ORIGINAL_PHASE_LLVM_ORACLE_CHANGED')
    producer = review.linked(binding['producerRecord'])
    rows = [r for r in runtime['records'] if r['record'] == binding['producerRecord']
            and r['mode'] == binding['side'] and binding['caseId'] in r['caseIds']]
    require(len(rows) == 1 and producer.get('status') == 'passed'
            and producer.get('inputsStable') is True and producer.get('processesStopped') is True
            and any(c['id'] == binding['caseId'] and c['passed'] is True for c in producer['cases']),
            'ORIGINAL_PHASE_LLVM_CURRENT_PRODUCER')
    path = review.local(binding['product'])
    llvm = [(name, digest) for name, digest in record['inputHashes'].items() if name.endswith('.ll')]
    require(len(llvm) == 1 and path.name == 'probe.exe.ll' and path.parent.name == binding['caseId']
            and producer['generatedOutputHashes'].get(str(path)) == llvm[0][1],
            'ORIGINAL_PHASE_LLVM_CURRENT_PRODUCT_CHANGED')
    cleanup = binding.get('cleanup')
    if cleanup is not None:
        for reference in cleanup.values():
            review.linked(reference)
    product_root = review.source_root if path.is_relative_to(review.source_root) else review.root
    archive = None
    if (cleanup is not None and not path.exists() and binding['side'] == 'paired'
            and 'compilerPreflight' in review.manifest):
        archive = _retired_llvm_inputs(review, product_root, producer)
    authority.validate_fixture_binary(product_root, {'path': str(path), 'sha256': llvm[0][1]}, cleanup,
                                      archived_inputs=archive)
    if path.exists():
        require(review.hashes.hash(path) == llvm[0][1], 'ORIGINAL_PHASE_LLVM_CURRENT_PRODUCT_CHANGED')


def llvm_assertions(review, saved):
    qualified = review.linked(saved['qualification'])
    require(qualified['originalCommonLlvmAssertions'] == saved['completed'] == saved['total'] == 68
            and len(qualified['llvmProofs']) == saved['completedRecords'] == saved['totalRecords'] == 10,
            'ORIGINAL_PHASE_LLVM_SCOPE')
    current = qualified.get('status') == 'current-placement-original-llvm68-qualified'
    bindings = {}
    if current:
        # Historical predicate facts are not a request to re-authorize the old
        # deletion against today's compiler inputs. Each LLVM digest is instead
        # bound below to an independently authenticated current product.
        baseline = review.linked(qualified['originalAdmission'])
        original = review.linked(baseline['qualification'])
        runtime = review.verify_proof(qualified['currentRuntimeAdmission'])
        require(baseline['completed'] == baseline['total'] == 68
                and runtime['status'] == 'verified-original-generic-observation-set'
                and runtime['completed'] == runtime['total'] == 56,
                'ORIGINAL_PHASE_LLVM_CURRENT_SCOPE')
        originals = {(Path(r['path']).parent.name, review.linked(r)['fixture']): r
                     for r in original['llvmProofs']}
        rows = qualified['currentLlvmProductBindings']
        bindings = {(r['side'], r['fixture']): r for r in rows}
        require(len(bindings) == len(rows) == len(originals) == 10
                and set(bindings) == set(originals), 'ORIGINAL_PHASE_LLVM_CURRENT_BINDING_SCOPE')
    retired = {review.local(r['path']): r for r in qualified['retiredGeneratedInputs']}
    counts, identities = {'managed': 0, 'paired': 0}, set()
    for item in qualified['llvmProofs']:
        record = review.linked(item)
        side = item.get('side', Path(item['path']).parent.name) if current else Path(item['path']).parent.name
        require(side in counts and record['status'] == 'passed' and record['failure'] is None
                and record['completed'] == record['total'] == 1 and record['inputsStable'] is True
                and record['criterion'] == 'common-original-llvm' and record['target'] == 'windows-x64'
                and record['inputHashes'] == record['inputHashesEnd'] == item['inputHashes']
                and record['assertionStates'] == item['assertionStates']
                and record['assertions'] == list(record['assertionStates']), 'ORIGINAL_PHASE_LLVM_RECORD')
        identity = (side, record['fixture'])
        require(identity not in identities, 'ORIGINAL_PHASE_LLVM_DUPLICATE')
        identities.add(identity)
        if current:
            require(bindings[identity]['assertionProof'] == item, 'ORIGINAL_PHASE_LLVM_CURRENT_BINDING_SCOPE')
            current_llvm_product(review, bindings[identity], runtime, record, originals[identity])
        removed = []
        for name, digest in record['inputHashes'].items():
            if current and name.endswith('.ll'):
                # current_llvm_product authenticated this exact digest through
                # the current producer and its live bytes or own cleanup proof.
                continue
            path = review.local(name)
            if path.exists():
                require(review.hashes.hash(path) == digest, 'ORIGINAL_PHASE_LLVM_INPUT_CHANGED')
            else:
                require(path in retired and path.suffix == '.ll' and retired[path]['sha256'] == digest,
                        'ORIGINAL_PHASE_LLVM_UNPROVED_MISSING_INPUT')
                item = retired[path]
                for ref in (item['cleanupPlan'], item['cleanupExecution']):
                    review.linked(ref)
                authority.validate_fixture_binary(review.root, {'path': str(path), 'sha256': digest},
                    {'plan': item['cleanupPlan'], 'execution': item['cleanupExecution']})
                removed.append(path)
        require(len(removed) <= 1 if current else len(removed) == 1,
                'ORIGINAL_PHASE_LLVM_RETIRED_INPUT_SCOPE')
        for name, digest in record['assertionStates'].items():
            path = review.local(name)
            if digest is None:
                require(not path.exists(), 'ORIGINAL_PHASE_LLVM_ORACLE_PRESENCE_CHANGED')
            else:
                require(review.hashes.hash(path) == digest and record['inputHashes'].get(name) == digest,
                        'ORIGINAL_PHASE_LLVM_ORACLE_CHANGED')
                counts[side] += sum(bool(line.strip()) for line in path.read_text(encoding='utf-8-sig').splitlines())
    require(counts == saved['sides'] == {'managed': 34, 'paired': 34}, 'ORIGINAL_PHASE_LLVM_ASSERTION_COUNT')
    require({(r['side'], r['fixture']) for r in saved['records']} == identities,
            'ORIGINAL_PHASE_LLVM_ADMISSION_CHANGED')
    return saved


def recursive_sdk(review, saved):
    qualified = review.linked(saved['qualification'])
    if 'currentProof' in saved:
        return current_recursive_sdk(review, saved, qualified)
    require(qualified['status'] == 'passed' and qualified['completed'] == qualified['total']
            == saved['completed'] == saved['total'] == len(saved['records']) == 13
            and [r['id'] for r in qualified['cases']] == [r['id'] for r in saved['records']],
            'ORIGINAL_PHASE_RECURSIVE_SDK_SCOPE')
    for original, row in zip(qualified['cases'], saved['records']):
        require(review.local(original['resultPath']) == review.local(row['sourceRecord']['path'])
                and original['sha256'] == row['sourceRecord']['sha256'], 'ORIGINAL_PHASE_RECURSIVE_SDK_IDENTITY')
        child = review.linked(row['sourceRecord'])
        proof = review.verify_proof(row['proof'])
        require(proof['completed'] == proof['total'] == 1 and child['id'] == row['id']
                and proof['observations'][0]['id'] == row['id']
                and review.local(proof['observations'][0]['childRecord']['path'])
                    == review.local(row['sourceRecord']['path']), 'ORIGINAL_PHASE_RECURSIVE_SDK_CASE')
    return saved


def current_recursive_sdk(review, saved, original):
    """Match the original per-case inputs to the current aggregate SDK run."""
    from verification_original_projection import _retained_sdk_diagnostic
    plan = review.linked(saved['inputPlan'])
    proof = review.verify_proof(saved['currentProof'])
    require(plan['status'] == 'historical-sdk-scope-pinned'
            and plan['target'] == 'windows-x64'
            and plan['originalSdk'] == saved['qualification']
            and original['status'] == 'verified-original-recursive-sdk13-observations'
            and original['completed'] == original['total'] == saved['completed'] == saved['total']
            == len(plan['cases']) == len(original['records']) == 13,
            'ORIGINAL_PHASE_RECURSIVE_SDK_SCOPE')
    require(proof['status'] == 'verified-original-sdk-simple-observations',
            'ORIGINAL_PHASE_RECURSIVE_SDK_PRODUCER')
    manifest = review.linked(proof['manifest'])
    require(manifest['compiler'] == plan['compiler'] and plan['total'] == 13,
            'ORIGINAL_PHASE_RECURSIVE_SDK_COMPILER')
    ids = [case['id'] for case in plan['cases']]
    retained = plan.get('retainedFrozenDiagnostics', [])
    retained_ids = [entry['id'] for entry in retained]
    new_ids = [case_id for case_id in ids if case_id not in retained_ids]
    require(len(set(ids)) == len(ids) and len(set(retained_ids)) == len(retained_ids)
            and set(retained_ids) <= set(ids)
            and proof['completed'] == proof['total'] == len(new_ids)
            and [result['id'] for result in proof['observations']] == new_ids,
            'ORIGINAL_PHASE_RECURSIVE_SDK_SCOPE')
    current = review.linked(proof['record'])
    by_id = {entry['id']: entry for entry in retained}
    for case, old in zip(plan['cases'], original['records'], strict=True):
        require(case['id'] == old['id']
                and review.local(case['originalRecord']['path']) == review.local(old['sourceRecord']['path'])
                and case['originalRecord']['sha256'] == old['sourceRecord']['sha256'],
                'ORIGINAL_PHASE_RECURSIVE_SDK_IDENTITY')
        record = review.linked(old['sourceRecord'])
        original_source = review.local(case['originalSource']['path'])
        original_expected = review.local(case['originalExpected']['path'])
        require(record['id'] == case['id'] and record['status'] == 'passed'
                and record['oracle']['expectedPath'] == str(original_expected)
                and record['processes'][0]['commandInputHashes'].get(str(original_source))
                == case['originalSource']['sha256'], 'ORIGINAL_PHASE_RECURSIVE_SDK_ORIGINAL_INPUT')
        retained_entry = by_id.get(case['id'])
        if retained_entry is not None:
            _, frozen, fixture_root = _retained_sdk_diagnostic(review, retained_entry, record)
        for original_path, current_path in (('originalSource', 'source'), ('originalExpected', 'expected')):
            old_input, new_input = case[original_path], case[current_path]
            old_path, new_path = review.local(old_input['path']), review.local(new_input['path'])
            require(old_path.relative_to(review.root) == new_path.relative_to(review.source_root)
                    and review.hashes.hash(old_path) == old_input['sha256']
                    and review.hashes.hash(new_path) == new_input['sha256']
                    and old_path.read_bytes().replace(b'\r\n', b'\n') == new_path.read_bytes().replace(b'\r\n', b'\n'),
                    'ORIGINAL_PHASE_RECURSIVE_SDK_INPUT_CHANGED')
            if retained_entry is None:
                require(current['fixtureInputHashes'].get(str(new_path)) == new_input['sha256'],
                        'ORIGINAL_PHASE_RECURSIVE_SDK_INPUT_CHANGED')
            else:
                saved_path = review.local(retained_entry[current_path]['path'])
                require(saved_path.relative_to(fixture_root) == new_path.relative_to(review.source_root)
                        and frozen['fixtureInputHashes'].get(str(saved_path)) == retained_entry[current_path]['sha256']
                        and saved_path.read_bytes().replace(b'\r\n', b'\n')
                            == new_path.read_bytes().replace(b'\r\n', b'\n'),
                        'ORIGINAL_PHASE_RECURSIVE_SDK_INPUT_CHANGED')
    return saved


def exact_aliases(review, saved):
    qualified = review.linked(saved['qualification'])
    current = saved.get('currentRequalification') is True
    for name, digest in qualified['inputPins'].items():
        require(review.hashes.hash(review.local(name)) == digest, 'ORIGINAL_PHASE_ALIAS_INPUT_CHANGED')
    contracts = [review.linked({'path': name, 'sha256': digest})
                 for name, digest in qualified['inputPins'].items()
                 if Path(name).name in ('contract-31.json', 'contract.json')]
    require(len(contracts) == 2 and saved['completed'] == saved['total'] == len(saved['records']) == 2
            and {r['side'] for r in saved['records']} == {'managed', 'paired'},
            'ORIGINAL_PHASE_ALIAS_SCOPE')
    for row in saved['records']:
        declared = qualified['observations'][row['side']]
        old = [c for contract in contracts for c in contract['cases'] if c['id'] == row['originalCaseId']]
        new = [c for contract in contracts for c in contract['cases'] if c['id'] == row['reusedCaseId']]
        require(len(old) == len(new) == 1
                and {k: v for k, v in old[0].items() if k != 'id'}
                    == {k: v for k, v in new[0].items() if k != 'id'}
                and declared['result'] == row['originalRecord' if current else 'record']
                and declared['originalCaseId'] == row['originalCaseId']
                and declared['caseId'] == row['reusedCaseId']
                and declared['profile'] == ['-O1', '--jobs', '4']
                and review.hashes.hash(review.local(new[0]['source'])) == declared['sourceSha256'],
                'ORIGINAL_PHASE_ALIAS_CASE_CHANGED')
        review.linked(row['record'])
        require(bool(row['verifiedRecordProofs']), 'ORIGINAL_PHASE_ALIAS_OBSERVATION_MISSING')
        for reference in row['verifiedRecordProofs']:
            proof = review.verify_proof(reference)
            matches = [r for r in proof['records'] if r['record'] == row['record']]
            require(len(matches) == 1 and row['reusedCaseId'] in matches[0]['caseIds'],
                    'ORIGINAL_PHASE_ALIAS_OBSERVATION_MISSING')
            if current:
                require(proof['status'] == 'verified-original-generic-observation-set',
                        'ORIGINAL_PHASE_ALIAS_OBSERVATION_MISSING')
                manifest = review.linked({**proof['manifest'],
                    'path': str(review.source_root / proof['manifest']['path'])})
                matched, = [r for r in manifest['records'] if r['record'] == row['record']]
                current_contract = review.linked(matched['contract'])
                current_case, = [c for c in current_contract['cases'] if c['id'] == row['reusedCaseId']]
                require(matched['mode'] == row['side'] and current_case == new[0]
                        and [current_contract['harnessBuildOptimization'], '--jobs',
                             str(current_contract['harnessBuildJobs'])] == declared['profile']
                        and review.hashes.hash(review.local(review.source_root / current_case['source']))
                        == declared['sourceSha256'], 'ORIGINAL_PHASE_ALIAS_CURRENT_RECIPE_CHANGED')
    return saved
