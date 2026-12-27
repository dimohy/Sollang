"""Source and original-observation admission for the versioned semantic model.

Original producers remain immutable. This module consumes their complete
recorded scopes without changing their runtime contracts or inventing new runs.
"""
import hashlib
from pathlib import Path

from completed_artifact_plan import parse_record, read_record
from verification_observations import InputSnapshot, require
from verification_required_scope import phase_scope_preflight, registered_source_worktree

MODEL = 'required-original-scope-observations-v1'
ROOT = Path(__file__).resolve().parent.parent


class OriginalScopeReview:
    def __init__(self, root, manifest):
        self.root = Path(root).resolve()
        self.source_root = self.root
        self.hashes = InputSnapshot()
        self.manifest_path = self.local(manifest)
        require(self.manifest_path.is_relative_to(self.root), 'ORIGINAL_PHASE_REFERENCE_BOUNDARY')
        self.hashes.hash(self.manifest_path)
        self.manifest = read_record(self.manifest_path, self.root)
        require(self.manifest.get('schemaVersion') == 1
                and self.manifest.get('executionEvidenceModel') == MODEL
                and self.manifest.get('phase') == 'semantic-analysis', 'ORIGINAL_PHASE_UNKNOWN_MODEL')
        require(self.manifest.get('claimsGoalComplete') is False, 'ORIGINAL_PHASE_CANNOT_CLAIM_GOAL')
        current_source_root = self.manifest.get('currentSourceRoot')
        if current_source_root is not None:
            self.source_root = Path(current_source_root).resolve()
            registered_source_worktree(self.root, self.source_root)
        self.verified_proofs = {}

    def local(self, name):
        from source_phase_context import authority
        path = Path(name)
        base = (self.source_root if path.is_absolute() and path.is_relative_to(self.source_root)
                else self.root)
        try:
            return authority.phase_path(base, name)
        except authority.PhaseClosureError as error:
            raise ValueError('VERIFICATION_OBSERVATION_ORIGINAL_PHASE_REFERENCE_BOUNDARY') from error

    def linked(self, reference):
        path = self.local(reference['path'])
        require(self.hashes.hash(path) == reference['sha256'].upper(), 'ORIGINAL_PHASE_REFERENCE_CHANGED')
        data = path.read_bytes()
        require(hashlib.sha256(data).hexdigest().upper() == reference['sha256'].upper(),
                'ORIGINAL_PHASE_REFERENCE_CHANGED')
        return parse_record(data, self.root)

    def reference(self, path):
        path = self.local(path)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def compiler_reference(self, reference, side):
        selected = self.manifest['compilerBinaries'][side]
        path, expected = self.local(reference['path']), self.local(self.source_root / selected['path'])
        if path == expected:
            require(reference['sha256'].upper() == selected['sha256'], 'ORIGINAL_PHASE_OBSERVED_COMPILER_CHANGED')
        else:
            require(side == 'managed' and path == expected.with_suffix('.exe'),
                    'ORIGINAL_PHASE_OBSERVED_COMPILER_CHANGED')
            build_ref = self.manifest['buildViews']['managed']
            build = self.linked({**build_ref, 'path': str(self.source_root / build_ref['path'])})
            birth_ref = build['actualBuildRecord']
            birth = self.linked({**birth_ref, 'path': str(self.source_root / birth_ref['path'])})
            require(birth['generatedOutputHashes'].get(str(path)) == reference['sha256'].upper(),
                    'ORIGINAL_PHASE_APPHOST_BIRTH_CHANGED')
        require(self.hashes.hash(path) == reference['sha256'].upper(), 'ORIGINAL_PHASE_OBSERVED_COMPILER_CHANGED')

    def runtime_compiler_pin(self, record, side):
        primary = self.manifest['compilerBinaries'][side]
        require(record['inputHashes'].get(str(self.local(self.source_root / primary['path']))) == primary['sha256'],
                'ORIGINAL_PHASE_RUNTIME_COMPILER_PIN_MISSING')

    def domain_compilers(self, saved, status, *, proof_root=None):
        proof_root = self.root if proof_root is None else proof_root
        ref = saved['qualification']
        qualified = self.linked({**ref, 'path': str(proof_root / ref['path'])})
        if status in ('verified-original-library-abi-read-only', 'verified-original-cache-production-read-only'):
            library = status == 'verified-original-library-abi-read-only'
            if library:
                from verification_focused_proof import _library_workflow_actions
                actions = _library_workflow_actions(qualified,
                    lambda ref: (self.local(proof_root / ref['path']),
                                 self.linked({**ref, 'path': str(proof_root / ref['path'])})),
                    self.hashes, root=proof_root)
            else:
                # Legacy workflows also contain the companion cache API commands.
                if qualified['status'] == 'passed-current-cache-api8-and-production9':
                    workflow = self.linked(qualified['originalExecutionPlan'])
                    actions = [a.get('args', []) for stage in workflow['stages']
                               for a in stage.get('actions', [])]
                else:
                    actions = []
            for args in actions:
                for flag in ('--compiler', '--native-compiler'):
                    if flag in args:
                        path = self.local(args[args.index(flag)+1])
                        if library:
                            side = 'selfhost' if flag == '--native-compiler' else 'managed'
                        else:
                            side = 'selfhost' if path == self.local(self.source_root / self.manifest['compilerBinaries']['selfhost']['path']) else 'managed'
                        self.compiler_reference({'path': str(path), 'sha256': self.hashes.hash(path)}, side)
            for group in qualified['groups']:
                if status == 'verified-original-cache-production-read-only' and group['kind'] == 'api':
                    continue
                record = self.linked(group['result'])
                side = 'managed' if group['mode'] == 'managed' else 'selfhost'
                self.runtime_compiler_pin(record, side)
                if status == 'verified-original-cache-production-read-only' and not actions and group['kind'] == 'numeric':
                    path = self.local(record['processes'][0]['command'][0])
                    self.compiler_reference({'path': str(path), 'sha256': record['inputHashes'].get(str(path), '')}, side)
        elif status == 'verified-original-registry-read-only':
            record = self.linked(qualified['managedResult'])
            runs = [p for p in record['processes'] if p['command'][0] == 'dotnet'
                    and p['command'][-1] == 'registered-type-universe-named-vectors']
            require(len(runs) == 1, 'ORIGINAL_PHASE_REGISTRY_COMPILER_COMMAND')
            path = self.local(runs[0]['command'][2])
            self.compiler_reference({'path': str(path), 'sha256': record['inputHashes'][str(path)]}, 'managed')
            self.runtime_compiler_pin(record, 'managed')
        else:
            from verification_coroutine_observations import coroutine_matrix_references
            for side, reference in coroutine_matrix_references(qualified).items():
                record = self.linked(reference)
                self.compiler_reference({'path': record['compilerPath'],
                    'sha256': record['expectedCompilerSha256']}, side)

    def source_context(self):
        from source_phase_context import source_sets, validate_build
        inventory = self.linked(self.manifest['reviewedInventory'])
        require(inventory.get('status') == 'reviewed' and inventory.get('phase') == 'semantic-analysis',
                'ORIGINAL_PHASE_SOURCE_REVIEW_MISSING')
        require(inventory['requiredOriginalScopeBindings'] == self.manifest['requiredOriginalScopeBindings'],
                'ORIGINAL_PHASE_SCOPE_REFERENCE_CHANGED')
        current_source_root = self.manifest.get('currentSourceRoot')
        current_association = self.manifest.get('currentSourceAssociation')
        scope = phase_scope_preflight(self.root, self.manifest, current_source_root=current_source_root,
                                      current_source_association=current_association)
        source_root = Path(scope['currentSourceRoot']) if current_source_root is not None else self.root
        binding = self.linked(self.manifest['requiredOriginalScopeBindings'])
        frozen = self.linked(binding['sourceInventory'])
        original = next(row['decisionInventory'] for row in frozen['phaseProgress']
                        if row['phase'] == 'semantic-analysis')
        require(all(inventory[key] == original[key] for key in
                    ('sourceScopes', 'requiredDecisionIds', 'decisions'))
                and self.manifest['decisionIds'] == inventory['requiredDecisionIds'],
                'ORIGINAL_PHASE_REVIEW_SCOPE_CHANGED')
        primary, expanded = source_sets(source_root, 'semantic-analysis', inventory)

        def current_path(name):
            if current_source_root is None:
                return self.local(name)
            from source_phase_context import authority
            path = authority.phase_path(source_root, name)
            require(path.is_relative_to(source_root), 'ORIGINAL_PHASE_CURRENT_BUILD_REFERENCE_BOUNDARY')
            return path

        def current_record(ref):
            path = current_path(ref['path'])
            data = path.read_bytes()
            digest = ref['sha256'].upper()
            require(self.hashes.hash(path) == digest and hashlib.sha256(data).hexdigest().upper() == digest,
                    'ORIGINAL_PHASE_REFERENCE_CHANGED')
            return parse_record(data, self.root)

        for side in ('managed', 'selfhost'):
            build = current_record(self.manifest['buildViews'][side])
            binary = self.manifest['compilerBinaries'][side]
            require(set(binary) == {'path', 'sha256'}, 'ORIGINAL_PHASE_COMPILER_IDENTITY')
            current_record(build['actualBuildRecord'])
            validate_build(source_root, 'semantic-analysis', side, build, expanded[side], binary)
            require(self.hashes.hash(current_path(binary['path'])) == binary['sha256'],
                    'ORIGINAL_PHASE_COMPILER_CHANGED')
            for name, digest in expanded[side].items():
                require(self.hashes.hash(current_path(name)) == digest, 'ORIGINAL_PHASE_SOURCE_CHANGED')
        association = (current_record(current_association) if current_association is not None
                       else self.linked(binding['currentSourceAssociation']))
        associated = {s['source']: s['sha256'] for s in association['sources']}
        require(associated == expanded['managed'] | expanded['selfhost'], 'ORIGINAL_PHASE_SOURCE_ASSOCIATION_CHANGED')
        return inventory, binding, primary, expanded, scope

    def verify_proof(self, reference):
        """Re-run existing read-only consumers, never the underlying programs."""
        from verification_focused_proof import (observation_set, registry_observations,
            library_observations, command_plan_observations)
        path = self.local(reference['path'])
        key = str(path)
        saved = self.linked(reference)
        if key in self.verified_proofs:
            return self.verified_proofs[key]
        status = saved.get('status')
        proof_root = self.source_root if path.is_relative_to(self.source_root) else self.root
        if status == 'verified-original-generic-observation-set':
            manifest_ref = saved['manifest']
            manifest_path = self.local(proof_root / manifest_ref['path'])
            plan = self.linked({**manifest_ref, 'path': str(manifest_path)})
            for item in plan['records']:
                require(item['mode'] in ('managed', 'paired'), 'ORIGINAL_PHASE_OBSERVATION_SIDE')
                side = 'managed' if item['mode'] == 'managed' else 'selfhost'
                self.compiler_reference(item['compiler'], side)
                raw = self.linked(item['record'])
                self.runtime_compiler_pin(raw, side)
            actual = observation_set(proof_root, manifest_path)
        elif status == 'verified-original-focused-command-plan-read-only':
            record = self.linked(saved['record'])
            plan = self.linked(saved['plan'])
            primary = self.manifest['compilerBinaries']['selfhost']
            require(record['inputHashes'].get(str(self.local(self.source_root / primary['path'])))
                    == primary['sha256'], 'ORIGINAL_PHASE_COMMAND_COMPILER_PIN_MISSING')
            for group in plan['cases']:
                for step in group['steps']:
                    if step['kind'] == 'build':
                        compiler = self.local(step['command'][0])
                        self.compiler_reference({'path': str(compiler),
                            'sha256': record['inputHashes'].get(str(compiler), '')}, 'selfhost')
            actual = command_plan_observations(self.local(saved['record']['path']), self.local(saved['plan']['path']))
        elif status == 'verified-original-sdk-simple-observations':
            from verification_sdk_observations import sdk_observations
            plan = self.linked(saved['manifest'])
            self.compiler_reference(plan['compiler'], 'managed')
            actual = sdk_observations(self.local(saved['manifest']['path']), root=proof_root)
            # Recompute with the current SDK reader. A different original reader must
            # have its own authenticated bytes in the read-only tool registry.
            if actual['consumer'] != saved['consumer']:
                from source_phase_context import authority
                reader = saved['consumer']
                require(actual['consumer']['path'] == reader['path']
                        and self.local(reader['path']) == self.root / 'scripts/verification_sdk_observations.py',
                        'ORIGINAL_PHASE_PROOF_RESULT_CHANGED')
                original = authority.phase_input_file(self.root, reader['path'], reader['sha256'])
                require(self.hashes.hash(original) == reader['sha256'].upper(),
                        'ORIGINAL_PHASE_PROOF_RESULT_CHANGED')
                actual['consumer'] = dict(actual['consumer'], sha256=reader['sha256'])
        elif status == 'verified-current-original-sdk-storage':
            from verification_original_projection import verify_original_record
            row = saved['originalProjection']
            require(row['record']['path'] == 'artifacts/verification/runs/0136fee7f156/storage-borrow/managed10/result.json'
                    and row.get('originalSpecialProjection', {}).get('kind') == 'sdk-simple-record-v1'
                    and len(row['proofs']) == 1
                    and self.linked(row['proofs'][0]).get('status') == 'verified-original-sdk-simple-observations',
                    'ORIGINAL_PHASE_STORAGE_SDK_PRODUCER_SCOPE')
            verified = verify_original_record(self, row, set())
            require(verified == saved['verified'] and verified['specialObservations'] == 10
                    and saved['completedCases'] == saved['totalCases'] == 10,
                    'ORIGINAL_PHASE_STORAGE_SDK_PRODUCER_SCOPE')
            actual = saved
        elif status in ('verified-original-native-exact-producer-observations',
                        'verified-original-native6-reuse-scope'):
            from phase_native_producers import native_producer
            actual = native_producer(self, saved)
        elif status == 'verified-original-function-symbol-observation':
            from phase_native_producers import function_symbol_observation
            actual = function_symbol_observation(self, saved)
        elif status in ('verified-original-placement-llvm-assertion-records',
                        'verified-original-recursive-sdk13-observations',
                        'verified-original-static-inventory-aliases'):
            from phase_auxiliary_observations import llvm_assertions, recursive_sdk, exact_aliases
            consume = {'verified-original-placement-llvm-assertion-records': llvm_assertions,
                       'verified-original-recursive-sdk13-observations': recursive_sdk,
                       'verified-original-static-inventory-aliases': exact_aliases}[status]
            actual = consume(self, saved)
        elif status in ('verified-original-registry-read-only',
                        'verified-original-library-abi-read-only',
                        'verified-original-cache-production-read-only',
                        'verified-original-coroutine-matrices-read-only'):
            # Exact statuses are deliberately explicit; arbitrary passed flags
            # cannot choose a consumer or bypass its original domain contract.
            qualification = self.local(proof_root / saved['qualification']['path'])
            self.domain_compilers(saved, status, proof_root=proof_root)
            if status == 'verified-original-registry-read-only':
                actual = registry_observations(qualification, root=proof_root)
            elif status == 'verified-original-library-abi-read-only':
                resolver = None
                if 'compilerPreflight' in self.manifest:
                    from phase_compiler_preflight import projection_preflight
                    resolver = projection_preflight(self, proof_root).resolve
                actual = library_observations(qualification, root=proof_root, input_resolver=resolver)
            elif status == 'verified-original-cache-production-read-only':
                from verification_cache_observations import cache_observations
                actual = cache_observations(qualification, root=proof_root)
            else:
                from verification_coroutine_observations import coroutine_observations
                actual = coroutine_observations(qualification)
        else:
            raise ValueError('ORIGINAL_PHASE_UNSUPPORTED_PRODUCER: ' + str(status))
        require(actual == saved, 'ORIGINAL_PHASE_PROOF_RESULT_CHANGED')
        self.verified_proofs[key] = actual
        return actual

    def source_and_original_admission(self):
        inventory, binding, primary, expanded, scope = self.source_context()
        original = self.linked(binding['fullOriginalIntake'])
        observed = self.verify_proof(self.manifest['fullOriginalObservationProof'])
        total = original['strictUniqueExecutionsPerCompiler'] * 2
        require(observed['completed'] == observed['total'] == total,
                'ORIGINAL_PHASE_FULL_ORIGINAL_SCOPE_INCOMPLETE')
        result = {'schemaVersion': 1, 'status': 'source-and-full-original-observation-admitted-not-phase-closure',
                  'phase': 'semantic-analysis', 'executionEvidenceModel': MODEL,
                  'completedDecisionScopes': scope['completed'], 'totalDecisionScopes': scope['total'],
                  'originalObservations': total, 'primaryCounts': {k: len(v) for k, v in primary.items()},
                  'sourceHashes': expanded, 'compilerBinaries': self.manifest['compilerBinaries'],
                  'reviewedInventory': self.manifest['reviewedInventory'],
                  'scopeBindings': self.manifest['requiredOriginalScopeBindings'],
                  'fullOriginalObservationProof': self.manifest['fullOriginalObservationProof'],
                  'phaseCompletionCredit': 0, 'newCompilerInvocations': 0,
                  'remaining': ['specialized-and-transitive-original-producer-consumption',
                                'managed-first-source-comparison-and-paired-canonical-records']}
        result['manifest'] = self.reference(self.manifest_path)
        self.hashes.finish()
        return result

    def proof_records(self, proof):
        """Identify only records actually handled by a specific producer reader."""
        status = proof['status']
        if status == 'verified-original-generic-observation-set':
            return [row['record'] for row in proof['records']]
        if status == 'verified-original-function-symbol-observation':
            return [proof['originalRecord']]
        if 'record' in proof:
            return [proof['record']]
        qualified = self.linked(proof['qualification'])
        if status == 'verified-original-registry-read-only':
            return [qualified[k] for k in ('managedResult', 'sourceObserverBuild', 'nativeResult')]
        if status == 'verified-original-library-abi-read-only':
            return [g['result'] for g in qualified['groups']]
        if status == 'verified-original-cache-production-read-only':
            return [g['result'] for g in qualified['groups'] if g['kind'] != 'api']
        if status == 'verified-original-coroutine-matrices-read-only':
            from verification_coroutine_observations import coroutine_matrix_references
            return list(coroutine_matrix_references(qualified).values())
        raise ValueError('ORIGINAL_PHASE_UNSUPPORTED_RECORD_MEMBERSHIP: '+status)

    def projection_consumer(self, admitted):
        if 'projectionConsumer' in admitted:
            consumer = admitted['projectionConsumer']
            require(self.hashes.hash(self.local(consumer['path'])) == consumer['sha256'].upper(),
                    'ORIGINAL_PHASE_PROJECTION_CONSUMER_CHANGED')

    def all_original_admission(self):
        base = self.source_and_original_admission()
        binding = self.linked(self.manifest['requiredOriginalScopeBindings'])
        references = self.linked(binding['directReferenceInventory'])
        admitted = self.linked(binding['directAdmissionIndex'])
        self.projection_consumer(admitted)
        key = lambda r: (str(self.local(r['path'])).casefold(), r['sha256'].upper())
        required = {key(r) for r in references['records']}
        actual = {key(r['record']) for r in admitted['records']}
        require(required == actual and len(required) == len(admitted['records'])
                == admitted['completedRecords'] == admitted['totalIdentifiedRecords']
                and not admitted['remainingDirectRecords'], 'ORIGINAL_PHASE_DIRECT_SCOPE_INCOMPLETE')
        from verification_original_projection import verify_original_record
        seen = set()
        for row in admitted['records']:
            verify_original_record(self, row, seen)
        transitive = self.linked(binding['transitiveAdmission'])
        required_units = {'placement-llvm', 'recursive-sdk', 'recursive-native-positive6', 'static-alias'}
        require(set(transitive['units']) == required_units and transitive['remaining'] == [],
                'ORIGINAL_PHASE_TRANSITIVE_SCOPE_INCOMPLETE')
        units = {}
        for name, item in transitive['units'].items():
            proof = self.verify_proof({'path': item['evidence'], 'sha256': item['sha256']})
            require(proof['completed'] == item['completed'] == proof['total'] == item['total'],
                    'ORIGINAL_PHASE_TRANSITIVE_RESULT_CHANGED')
            units[name] = {'completed': proof['completed'], 'total': proof['total']}
        base.update(status='all-required-original-observations-admitted-not-canonical-phase-closure',
                    completedDirectRecords=len(actual), totalDirectRecords=len(required),
                    transitiveUnits=units, verifiedUniqueProofFiles=len(self.verified_proofs),
                    remaining=['managed-first-source-comparison-and-paired-canonical-records'])
        self.hashes.finish()
        return base

    def current_original_record_projections(self, index_reference):
        """Preview proved rows; this status cannot replace full phase admission.

        all_original_admission still requires every original record and all
        source/transitive/canonical requirements before entering this reader.
        """
        from verification_original_projection import verify_original_record
        admitted = self.linked(index_reference)
        self.projection_consumer(admitted)
        references = self.linked(admitted['referenceInventory'])
        key = lambda r: (str(self.local(r['path'])).casefold(), r['sha256'].upper())
        required = {key(r) for r in references['records']}
        require(required == {key(r['record']) for r in admitted['records']}
                and len(required) == len(admitted['records']) == admitted['totalIdentifiedRecords'],
                'ORIGINAL_PHASE_DIRECT_SCOPE_INCOMPLETE')
        proved = [row for row in admitted['records'] if row.get('proofs')]
        require(len(proved) == admitted['completedRecords'], 'ORIGINAL_PHASE_PROJECTION_COMPLETED_COUNT')
        seen, results = set(), []
        for row in proved:
            results.append(verify_original_record(self, row, seen))
        self.hashes.finish()
        return {'schemaVersion': 1, 'status': 'partial-original-record-projections-verified',
                'completedRecords': len(results), 'totalRecords': len(required),
                'genericCases': sum(row['cases'] for row in results),
                'uniqueGenericObservations': sum(x[0] == 'generic-build' for x in seen),
                'sharedOriginalCaseObservations': sum(row.get('sharedCases', 0) for row in results),
                'remainingRecords': len(required) - len(results),
                'directAdmissionIndex': index_reference, 'records': results,
                'phaseCompletionCredit': 0, 'newCompilerInvocations': 0,
                'claimsGoalComplete': False}
