"""Register original phase observations after verifying current source changes."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

from phase_expression_coverage import CORE, RECORDS
from phase_type_coverage import responsibility_partition
from source_phase_context import authority, source_sets, validate_build
from verification_focused_proof import closed_processes
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require
from verification_source_responsibilities import observe


ROOT = Path(__file__).resolve().parent.parent
MODEL = 'requalified-original-phase-observations-v1'
RETIRED_ROOT = Path('W:/MyWorks/Sollang-v05-verify')
ARCHIVE_ROOT = Path('artifacts/wr/verify')
SUPPORTED = {'type-commit': 49, 'control-flow': 22}
CONSUMED_SOURCE = 'selfhost/semantic/diagnostics.slg'
CONTEXT_SOURCE = 'selfhost/llvm/text/context_prepare.slg'
RUNTIME_SOURCE = 'selfhost/llvm/runtime.slg'
SOCKET_SOURCE = 'selfhost/llvm/emitter/socket_runtime.slg'
BROWSER_SOURCE = 'src/Sollang.Compiler/CodeGen/LlvmEmitter.Expressions.Core.cs'


def digest(data):
    return hashlib.sha256(data).hexdigest().upper()


def from_crlf(data):
    return data.replace(b'\r\n', b'\n')


class RequalifiedCoverage:
    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.hashes.hash(self.path)
        self.contract = read(self.path)
        self.phase = self.contract['phase']
        require(self.contract['schemaVersion'] == 1 and self.phase in SUPPORTED
                and self.contract['executionEvidenceModel'] == MODEL, 'REQUALIFIED_PHASE_CONTRACT')

    def local(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root), 'REQUALIFIED_PHASE_REFERENCE_BOUNDARY')
        return path

    def historical(self, name):
        path = Path(name)
        if path.is_absolute():
            require(path.is_relative_to(RETIRED_ROOT), 'REQUALIFIED_PHASE_HISTORICAL_ROOT')
            path = path.relative_to(RETIRED_ROOT)
        resolved = self.local(ARCHIVE_ROOT / path)
        require(resolved.is_relative_to(self.root / ARCHIVE_ROOT), 'REQUALIFIED_PHASE_HISTORICAL_ROOT')
        return resolved

    def reference(self, name):
        path = self.local(name)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def linked(self, ref, *, historical=False):
        path = (self.historical if historical else self.local)(ref['path'])
        require(self.hashes.hash(path) == ref['sha256'], 'REQUALIFIED_PHASE_REFERENCE_CHANGED')
        return read(path)

    def prior(self, row, inventory):
        original = self.linked(row['archivedScopedQualification'])
        if self.phase == 'type-commit':
            require(original['status'] == 'passed' and original['directStructuralClosurePassed'] is True
                    and original['verifiedCurrentPhases'] == [self.phase],
                    'REQUALIFIED_PHASE_HISTORICAL_CERTIFICATION')
            certification = self.linked(original['canonicalAcceptance'], historical=True)
            require(certification['phase'] == self.phase and certification['directStructuralDispatcherVerified'] is True
                    and certification['phaseSourceAndExecutionPreflightsPassed'] is True
                    and certification['completed'] == certification['total'] == 49,
                    'REQUALIFIED_PHASE_HISTORICAL_CERTIFICATION')
            refs = certification['recordPaths']
        else:
            require(original['status'] == 'verified-current-parsing-and-control-flow'
                    and original['phase'] == self.phase and original['completeCurrentPhases'] == 2,
                    'REQUALIFIED_PHASE_HISTORICAL_CERTIFICATION')
            refs = original['inputBindings']
        normalize = authority.normalize_phase_digest_fields
        managed, compared, paired = (normalize(self.linked(refs[k], historical=True)) for k in RECORDS)
        require(self.historical(refs['sourceComparisonRecord']['path']) == self.local(row['originalComparison']['path'])
                and refs['sourceComparisonRecord']['sha256'] == row['originalComparison']['sha256']
                and compared['status'] == 'compared' and compared['phase'] == self.phase
                and compared['managedFirstRecord'] == refs['managedFirstRecord']
                and paired['sourceComparisonRecord'] == refs['sourceComparisonRecord']
                and compared['decisions'] == inventory['decisions'], 'REQUALIFIED_PHASE_ORIGINAL_COMPARISON')
        required = inventory['requiredDecisionIds']
        for record in (managed, paired):
            authority.phase_terminal_success(record)
            cases = record['cases']
            require(record['status'] == 'passed' and record['phase'] == self.phase
                    and record['mode'] == 'phase-exhaustive' and record['inputStable'] is True
                    and record['completed'] == record['total'] == len(cases)
                    and record['decisionIds'] == required and all(c['status'] == 'passed' for c in cases)
                    and {identity for c in cases for identity in c['decisionIds']} == set(required),
                    'REQUALIFIED_PHASE_ORIGINAL_EXECUTION_SCOPE')
        require(paired['sourceHashesStart'] == paired['sourceHashesEnd'] == compared['sourceHashes'],
                'REQUALIFIED_PHASE_ORIGINAL_INPUTS')
        return refs, compared['sourceHashes']

    def old_bytes(self, locator, expected, archive):
        if 'archive' in locator:
            require(self.local(locator['archive']) == self.root / ARCHIVE_ROOT / 'checkout.zip',
                    'REQUALIFIED_PHASE_SOURCE_ARCHIVE')
            data = archive.read(locator['member'])
        elif 'git' in locator:
            git = locator['git']
            blob = subprocess.check_output(['git', 'rev-parse', f"{git['commit']}:{git['path']}"], cwd=self.root)
            require(blob.decode().strip() == git['blob'], 'REQUALIFIED_PHASE_ORIGINAL_BLOB')
            data = subprocess.check_output(['git', 'cat-file', 'blob', git['blob']], cwd=self.root)
        else:
            path = self.local(locator['path'])
            require(path.is_relative_to(self.root / ARCHIVE_ROOT), 'REQUALIFIED_PHASE_SOURCE_ARCHIVE')
            self.hashes.hash(path)
            data = path.read_bytes()
        lf = from_crlf(data)
        variants = (data, lf, lf.replace(b'\n', b'\r\n'))
        old = next((item for item in variants if digest(item) == expected), None)
        require(old is not None, 'REQUALIFIED_PHASE_ORIGINAL_SOURCE_CHANGED')
        return old

    def source_delta(self, row, old_hashes, current_hashes):
        sources = {x['path']: x for x in row['sources']}
        require(sources.keys() == old_hashes.keys() == current_hashes.keys()
                and len(sources) == len(row['sources']) == row['comparedSourceCount'],
                'REQUALIFIED_PHASE_SOURCE_MEMBERSHIP')
        expected_changes = {RUNTIME_SOURCE, CONTEXT_SOURCE}
        if self.phase == 'type-commit':
            expected_changes.add(CONSUMED_SOURCE)
        else:
            expected_changes.update((BROWSER_SOURCE, SOCKET_SOURCE))
        actual_changes = set()
        archive_path = self.root / ARCHIVE_ROOT / 'checkout.zip'
        sig = self.hashes.signature(archive_path)
        with ZipFile(archive_path) as archive:
            for name, entry in sources.items():
                live = self.local(name)
                require(entry['priorSha256'] == old_hashes[name]
                        and entry['currentSha256'] == current_hashes[name] == self.hashes.hash(live),
                        'REQUALIFIED_PHASE_SOURCE_HASH_CHANGED')
                if old_hashes[name] == current_hashes[name]:
                    require(entry['classification'] == 'byte-identical', 'REQUALIFIED_PHASE_SOURCE_CLASSIFICATION')
                    continue
                now = from_crlf(live.read_bytes())
                if entry['classification'] == 'line-endings-only':
                    require(old_hashes[name] in (digest(now), digest(now.replace(b'\n', b'\r\n'))),
                            'REQUALIFIED_PHASE_NOT_LINE_ENDINGS')
                else:
                    require(entry['classification'] == 'content-changed'
                            and now != from_crlf(self.old_bytes(entry['originalBytes'], old_hashes[name], archive)),
                            'REQUALIFIED_PHASE_SOURCE_CLASSIFICATION')
                    actual_changes.add(name)
        require(self.hashes.signature(archive_path) == sig and actual_changes == expected_changes,
                'REQUALIFIED_PHASE_UNREVIEWED_CHANGE')

    def current_behavior(self, binaries, current_hashes):
        controls = self.contract['currentBehavior']
        semantic = self.linked(controls['consumedReceiver'])
        frozen = self.linked(controls['windowsExecutionIdentity'])
        require(semantic['completed'] == semantic['total'] == 2
                and {x['id'] for x in semantic['diagnosticComparisons'] if x['exactDiagnosticTextMatched'] is True}
                == {'X01R', 'X01S'}
                and semantic['retainedNativeCompiler'] == frozen['priorExecutable']
                and frozen['status'] == 'verified-frozen-execution-identity-reuse'
                and frozen['currentExecutable']['sha256'] == binaries['selfhost']['sha256']
                and frozen['managedCompilerSha256'] == binaries['managed']['sha256']
                and frozen['ignoredCoffTimestampLength'] == 4,
                'REQUALIFIED_PHASE_CONSUMED_RECEIVER_EVIDENCE')
        linux = self.linked(controls['linuxDeclarations'])
        linux_stage = self.linked(controls['linuxStage2'])
        batch = self.linked(linux_stage['exactBatch'])
        exact = {'1339-http-empty-request-body', '1341-http-persistent-pipeline'}
        require(linux['status'] == 'passed' and linux['inputsStable'] is True and linux['processesStopped'] is True
                and linux['completed'] == linux['total'] == 3
                and {x['id'] for x in linux['cases'] if x['passed'] and x['llvmAssemblyExit'] == 0
                     and all(x['declarations'][name] == 1 for name in ('close','poll','read','write'))}
                == exact | {'mouse-socket'}
                and linux_stage['status'] == 'verified-stage2-published'
                and linux_stage['compiler']['sha256'] == batch['compilerSha256']
                and batch['platform'] == 'linux' and batch['state'] == 'passed'
                and exact <= {x['Fixture'] for x in batch['results'] if x['Success'] is True and not x['Error']},
                'REQUALIFIED_PHASE_SHARED_LINUX_DECLARATIONS')
        if self.phase == 'control-flow':
            browser_ref = controls['browserStandardError']
            browser = self.linked(browser_ref)
            managed_case = browser['reusedManaged']
            managed = managed_case['compiler']
            require(browser['status'] == 'passed' and browser['completed'] == browser['total'] == 1
                    and browser['inputsStable'] is True and browser['processesStopped'] is True
                    and browser['case']['id'] == 'browser-stage2-standard-error' and browser['case']['passed'] is True
                    and managed_case['side'] == 'managed' and managed_case['passed'] is True
                    and managed['sha256'] == binaries['managed']['sha256']
                    and browser['currentNativeProduct']['sha256'] == binaries['selfhost']['sha256']
                    and self.reference(BROWSER_SOURCE)['sha256'] == current_hashes[BROWSER_SOURCE],
                    'REQUALIFIED_PHASE_BROWSER_STANDARD_ERROR')
            for name in ('build', 'assembly', 'runtime'):
                record = self.linked({**managed_case[name], 'sha256': managed_case[name]['sha256'].upper()})
                require(record['status'] == 'passed' and record['exit'] == 0 and record['processesStopped'] is True,
                        'REQUALIFIED_PHASE_BROWSER_MANAGED_EXECUTION')
            processes = closed_processes(browser, self.local(browser_ref['path']), self.hashes)
            require(len(processes) == 3 and all(x['exit'] == 0 for x in processes.values()),
                    'REQUALIFIED_PHASE_BROWSER_EXECUTION')
            for output in ('nativeLlvm', 'nativeWasm'):
                authority.validate_fixture_binary(self.root, browser['case'][output], controls['browserCleanup'])

    def expected(self):
        contract = self.contract
        inventory = contract['inventory']
        registry = read(self.root / 'scripts/contracts/structural-parity-detail.json')
        current = next(r['decisionInventory'] for r in registry['phaseProgress'] if r['phase'] == self.phase)
        require(all(inventory[k] == current[k] for k in CORE), 'REQUALIFIED_PHASE_INVENTORY_CHANGED')
        assessment = self.linked(contract['sourceDelta'])
        row, = [x for x in assessment['scope'] if x['phase'] == self.phase]
        prior_refs, old_hashes = self.prior(row, inventory)
        _, sources = source_sets(self.root, self.phase, inventory)
        combined = sources['managed'] | sources['selfhost']
        self.source_delta(row, old_hashes, combined)
        binaries = {}
        require(set(contract['buildViews']) == set(sources), 'REQUALIFIED_PHASE_BUILD_SIDES')
        for side, ref in contract['buildViews'].items():
            build = self.linked(ref)
            validate_build(self.root, self.phase, side, build, sources[side])
            self.linked(build['actualBuildRecord'])
            binaries[side] = {**build['binary'], 'buildRecord': ref['path'], 'buildRecordSha256': ref['sha256']}
        if self.phase == 'type-commit':
            evidence = self.linked(contract['sourceOnlyEvidence'])
            require(evidence == observe(self.local(evidence['contract']['path']), root=self.root)
                    and evidence['buildViews'] == contract['buildViews'], 'REQUALIFIED_PHASE_TYPE_SOURCE_ONLY')
            original_pair = self.linked(prior_refs['pairedRecord'], historical=True)
            original_contract = self.linked(original_pair['executionInputs']['contract'], historical=True)
            index = self.linked(original_contract['bindingIndex'], historical=True)
            responsibility_partition(inventory, [x['decisionId'] for x in evidence['rows']], index['units'])
            original_bindings = {case['id']: case['originalScopeBinding'] for case in original_pair['cases']}
            for unit in index['units']:
                binding = original_bindings[unit['decisionId']]
                require(binding['evidence'] == unit['proof'] and binding['execution'] == unit['execution']
                        and binding['kind'] == 'original-runtime-or-compiled-observer',
                        'REQUALIFIED_PHASE_TYPE_ORIGINAL_BINDING')
                self.linked(unit['proof'], historical=True)
                terminal = self.linked(unit['execution'], historical=True)
                require(terminal['status'] in ('passed', 'completed'), 'REQUALIFIED_PHASE_TYPE_ORIGINAL_RUN')
        self.current_behavior(binaries, combined)
        ids = inventory['requiredDecisionIds']
        require(len(ids) == SUPPORTED[self.phase], 'REQUALIFIED_PHASE_RESPONSIBILITY_COUNT')
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': self.phase, 'mode': 'phase-exhaustive',
                  'executionEvidenceModel': MODEL, 'completed': len(ids), 'total': len(ids), 'decisionIds': ids,
                  'cases': [{'id': i, 'decisionIds': [i], 'status': 'passed'} for i in ids],
                  'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
                  'executionInputs': {'runner': self.reference(__file__), 'contract': self.reference(self.path)},
                  'originalRecords': prior_refs, 'currentBehavior': contract['currentBehavior'],
                  'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': self.phase,
                      'sourceHashes': combined, 'decisions': inventory['decisions']}
        paired = {**common, 'compilerBinaries': binaries, 'sourceHashesStart': combined, 'sourceHashesEnd': combined}
        return inventory, managed, comparison, paired

    def register(self, *, assemble):
        inventory, managed, comparison, paired = self.expected()
        managed_path, comparison_path, paired_path = [self.local(inventory[k]) for k in RECORDS]
        if assemble:
            require(not any(p.exists() for p in (managed_path, comparison_path, paired_path)),
                    'REQUALIFIED_PHASE_OUTPUT_EXISTS')
            self.hashes.finish()
            write_json_atomic(managed_path, managed)
        comparison['managedFirstRecord'] = paired['managedFirstRecord'] = self.reference(managed_path)
        if assemble:
            write_json_atomic(comparison_path, comparison)
        paired['sourceComparisonRecord'] = self.reference(comparison_path)
        if assemble:
            write_json_atomic(paired_path, paired)
        else:
            records = ((managed_path, managed), (comparison_path, comparison), (paired_path, paired))
            require(all(read(p) == record for p, record in records), 'REQUALIFIED_PHASE_RECORD_CHANGED')
            self.hashes.finish()
        return {'status': 'assembled' if assemble else 'verified', 'phase': self.phase,
                'completed': paired['completed'], 'total': paired['total'], 'newCompilerInvocations': 0}


def validate_canonical(root, inventory):
    paired = read(root / inventory['pairedRecord'])
    check = RequalifiedCoverage(root, paired['executionInputs']['contract']['path'])
    require(all(inventory[k] == check.contract['inventory'][k] for k in CORE + RECORDS),
            'REQUALIFIED_PHASE_CANONICAL_SCOPE')
    return check.register(assemble=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    print(json.dumps(RequalifiedCoverage(ROOT, args.contract).register(assemble=args.assemble)))
