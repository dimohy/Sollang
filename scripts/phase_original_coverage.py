"""Canonical records for complete, versioned original-observation coverage.

Assembly reuses the closed admission execution. Canonical acceptance refreshes
the complete original consumers and current source/build review once per check.
The existing immutable positive-only producer modules remain untouched.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from phase_original_observations import MODEL, OriginalScopeReview
from source_phase_context import authority
from verification_observations import InputSnapshot, read, require
from verification_json_records import write_json_atomic

ROOT = Path(__file__).resolve().parent.parent
ADMISSION_PRODUCERS = ('phase_original_observations.py', 'phase_native_producers.py',
    'phase_auxiliary_observations.py', 'verification_focused_proof.py',
    'verification_cache_observations.py', 'verification_coroutine_observations.py',
    'verification_sdk_observations.py', 'verification_observations.py',
    'source_phase_context.py', 'verify-structural-parity-detail.py',
    'verification_required_scope.py', 'verification_execution.py')


class OriginalCoverage:
    def __init__(self, root, contract_path):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.contract_path = self.local(contract_path)
        self.hashes.hash(self.contract_path)
        self.contract = read(self.contract_path)
        require(self.contract.get('schemaVersion') == 1
                and self.contract.get('executionEvidenceModel') == MODEL,
                'ORIGINAL_COVERAGE_UNKNOWN_MODEL')
        self.manifest_path = self.local(self.contract['observationManifest']['path'])
        self.manifest = self.linked(self.contract['observationManifest'])
        self.review = OriginalScopeReview(self.root, self.manifest_path)

    def local(self, name):
        path = (self.root / name).resolve()
        require(path.is_relative_to(self.root), 'ORIGINAL_COVERAGE_REFERENCE_BOUNDARY')
        return path

    def reference(self, name):
        path = self.local(name)
        return {'path': path.relative_to(self.root).as_posix(), 'sha256': self.hashes.hash(path)}

    def linked(self, reference):
        path = self.local(reference['path'])
        data = path.read_bytes()
        require(self.hashes.hash(path) == reference['sha256'].upper()
                and hashlib.sha256(data).hexdigest().upper() == reference['sha256'].upper(),
                'ORIGINAL_COVERAGE_REFERENCE_CHANGED')
        return json.loads(data)

    def admission(self, *, refresh):
        value = self.linked(self.contract['admissionRecord'])
        run = self.linked(self.contract['admissionExecution'])
        require(run.get('status') == 'passed' and type(run.get('completed')) is int
                and type(run.get('total')) is int
                and run['completed'] == run.get('total') == 1
                and run.get('inputsStable') is True and run.get('processesStopped') is True
                and run.get('newCompilerInvocations') == 0 and not run.get('activeProcess')
                and len(run.get('processes', [])) == 1, 'ORIGINAL_COVERAGE_ADMISSION_NOT_CLOSED')
        require({str(self.root/'scripts'/name) for name in ADMISSION_PRODUCERS}.issubset(run['inputHashes'])
                and run['inputHashes'].get(str(self.manifest_path)) == self.contract['observationManifest']['sha256'],
                'ORIGINAL_COVERAGE_ADMISSION_PRODUCER_PINS_MISSING')
        if 'compilerPreflight' in self.manifest:
            revision = self.manifest['compilerPreflight']
            require(run['inputHashes'].get(str(self.local(revision['path']))) == revision['sha256']
                    and str(self.root/'scripts/phase_compiler_preflight.py') in run['inputHashes'],
                    'ORIGINAL_COVERAGE_PREFLIGHT_PINS_MISSING')
        for name, digest in run['inputHashes'].items():
            path = authority.phase_input_file(self.root, name, digest)
            require(self.hashes.hash(path) == digest.upper(), 'ORIGINAL_COVERAGE_ADMISSION_INPUT_CHANGED')
        process = run['processes'][0]
        require(type(process.get('exit')) is int and process['exit'] == 0
                and process.get('shutdownConfirmed') is True
                and process.get('naturalShutdownObservation', {}).get('outcome') == 'drained'
                and type(process.get('pid')) is int and process['pid'] > 0,
                'ORIGINAL_COVERAGE_ADMISSION_PROCESS')
        start, finish = (datetime.fromisoformat(process[k]) for k in ('startedAtUtc', 'finishedAtUtc'))
        require(start.tzinfo is not None and finish.tzinfo is not None
                and 0 <= (finish-start).total_seconds() <= run['caseBudgetSeconds'] == 360,
                'ORIGINAL_COVERAGE_ADMISSION_BUDGET')
        command = process['command']
        expected = [command[0], str(self.root/'scripts/verification_focused_proof.py'),
            '--original-phase-manifest', str(self.manifest_path), '--all-original-observations',
            '--output', str(self.local(self.contract['admissionRecord']['path']))]
        require(Path(command[0]).is_file()
                and Path(command[0]).name.lower() in ('python', 'python.exe', 'python3', 'python3.exe')
                and command == expected, 'ORIGINAL_COVERAGE_ADMISSION_COMMAND')
        execution_dir = self.local(self.contract['admissionExecution']['path']).parent
        for stream in ('stdout', 'stderr'):
            path = self.local(process[stream+'Path'])
            require(path.is_relative_to(execution_dir)
                    and self.hashes.hash(path) == process[stream+'Sha256'], 'ORIGINAL_COVERAGE_ADMISSION_STREAM')
        require(Path(process['stderrPath']).read_bytes() == b'', 'ORIGINAL_COVERAGE_ADMISSION_STDERR')
        stdout = json.loads(Path(process['stdoutPath']).read_bytes())
        require(stdout == {k: v for k, v in value.items() if k != 'sourceHashes'},
                'ORIGINAL_COVERAGE_ADMISSION_OUTPUT_CHANGED')
        inventory, binding, _, sources, _ = self.review.source_context()
        require(value['status'] == 'all-required-original-observations-admitted-not-canonical-phase-closure'
                and value['phase'] == 'semantic-analysis' and value['executionEvidenceModel'] == MODEL
                and value['manifest'] == self.contract['observationManifest']
                and value['reviewedInventory'] == self.manifest['reviewedInventory']
                and value['scopeBindings'] == self.manifest['requiredOriginalScopeBindings']
                and value['sourceHashes'] == sources
                and value['compilerBinaries'] == self.manifest['compilerBinaries']
                and value['completedDecisionScopes'] == value['totalDecisionScopes']
                    == len(inventory['requiredDecisionIds']), 'ORIGINAL_COVERAGE_ADMISSION_SCOPE')
        if refresh:
            current = self.review.all_original_admission()
            require(current == value, 'ORIGINAL_COVERAGE_CURRENT_OBSERVATIONS_CHANGED')
        self.review.hashes.finish()
        return inventory, binding, sources, value

    def common(self, inventory, binding, sources, *, paired):
        sides = ('managed', 'selfhost') if paired else ('managed',)
        hashes = {name: digest for side in sides for name, digest in sources[side].items()}
        cases = [{'id': r['decisionId'], 'decisionIds': [r['decisionId']], 'status': 'passed',
                  'originalScopeBinding': {'reference': self.manifest['requiredOriginalScopeBindings'],
                                           'row': index}}
                 for index, r in enumerate(binding['rows'])]
        return {'schemaVersion': 1, 'status': 'passed', 'phase': 'semantic-analysis',
                'mode': 'phase-exhaustive', 'executionEvidenceModel': MODEL,
                'countingUnit': 'complete required original decision observation scopes',
                'completed': len(cases), 'total': len(cases), 'cases': cases,
                'decisionIds': inventory['requiredDecisionIds'],
                'compilerBinaries': {side: {
                    **self.manifest['compilerBinaries'][side],
                    'buildRecord': self.manifest['buildViews'][side]['path'],
                    'buildRecordSha256': self.manifest['buildViews'][side]['sha256']}
                    for side in sides},
                'sourceHashesStart': hashes, 'sourceHashesEnd': hashes, 'inputStable': True,
                'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
                'executionInputs': {'runner': self.reference(Path(__file__)),
                                    'contract': self.reference(self.contract_path)},
                'reviewedInventory': self.manifest['reviewedInventory'],
                'originalAdmission': self.contract['admissionRecord'],
                'originalAdmissionExecution': self.contract['admissionExecution'],
                'newCompilerInvocations': 0, 'phaseCompletionCredit': 0,
                'evidenceMeaning': 'Current source/build review and complete original observation scopes; original execution contracts and producer evidence limits are retained.'}

    def physical_review(self, sources):
        physical = self.linked(self.contract['currentSourceReview'])
        combined = sources['managed'] | sources['selfhost']
        require(type(physical.get('sourceFilesConfirmed')) is int
                and type(physical.get('sourceFilesTotal')) is int
                and physical['sourceFilesConfirmed'] == physical['sourceFilesTotal'] == len(combined)
                and physical.get('sourceHashes') == combined,
                'ORIGINAL_COVERAGE_PHYSICAL_SOURCE_REVIEW_CHANGED')

    def expected(self, *, refresh):
        inventory, binding, sources, _ = self.admission(refresh=refresh)
        managed = self.common(inventory, binding, sources, paired=False)
        managed_ref = self.reference(inventory['managedFirstRecord'])
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': 'semantic-analysis',
            'managedFirstRecord': managed_ref, 'sourceHashes': sources['managed'] | sources['selfhost'],
            'decisions': inventory['decisions'], 'currentReview': self.contract['currentSourceReview'],
            'requiredOriginalScopeBindings': self.manifest['requiredOriginalScopeBindings'],
            'reviewedInventory': self.manifest['reviewedInventory'], 'sourceReviewOnly': True}
        self.physical_review(sources)
        paired = self.common(inventory, binding, sources, paired=True)
        paired['managedFirstRecord'] = managed_ref
        paired['sourceComparisonRecord'] = self.reference(inventory['sourceComparisonRecord'])
        return inventory, managed, comparison, paired

    def assemble(self):
        inventory, binding, sources, _ = self.admission(refresh=False)
        outputs = [self.local(inventory[k]) for k in ('managedFirstRecord', 'sourceComparisonRecord', 'pairedRecord')]
        require(not any(p.exists() for p in outputs), 'ORIGINAL_COVERAGE_EXISTING_OUTPUT_PROTECTED')
        self.physical_review(sources)
        managed = self.common(inventory, binding, sources, paired=False)
        write_json_atomic(outputs[0], managed)
        # The current source review is consumed after managed admission. The
        # unchanged runtime observations keep their actual historical times.
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': 'semantic-analysis',
            'managedFirstRecord': self.reference(outputs[0]),
            'sourceHashes': sources['managed'] | sources['selfhost'], 'decisions': inventory['decisions'],
            'currentReview': self.contract['currentSourceReview'],
            'requiredOriginalScopeBindings': self.manifest['requiredOriginalScopeBindings'],
            'reviewedInventory': self.manifest['reviewedInventory'], 'sourceReviewOnly': True}
        write_json_atomic(outputs[1], comparison)
        paired = self.common(inventory, binding, sources, paired=True)
        paired.update(managedFirstRecord=self.reference(outputs[0]), sourceComparisonRecord=self.reference(outputs[1]))
        write_json_atomic(outputs[2], paired)
        self.hashes.finish()
        return {'status': 'assembled-original-scope-coverage-not-canonical-acceptance',
                'completed': len(binding['rows']), 'total': len(binding['rows']),
                'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}


def validate_canonical(root, inventory):
    root = Path(root).resolve()
    paired_path = (root/inventory['pairedRecord']).resolve()
    require(paired_path.is_relative_to(root), 'ORIGINAL_COVERAGE_REFERENCE_BOUNDARY')
    paired_bytes = paired_path.read_bytes()
    paired = json.loads(paired_bytes)
    require(paired.get('executionEvidenceModel') == MODEL, 'ORIGINAL_COVERAGE_UNKNOWN_MODEL')
    check = OriginalCoverage(root, paired['executionInputs']['contract']['path'])
    paired_ref = {'path': paired_path.relative_to(root).as_posix(),
                  'sha256': hashlib.sha256(paired_bytes).hexdigest().upper()}
    require(check.linked(paired_ref) == paired, 'ORIGINAL_COVERAGE_CANONICAL_RECORD_CHANGED')
    check.linked(paired['executionInputs']['contract'])
    # Reject malformed phase records before paying for the complete original
    # observation refresh. Keep every record pinned throughout that refresh.
    actual_managed = check.linked(check.reference(inventory['managedFirstRecord']))
    actual_comparison = check.linked(check.reference(inventory['sourceComparisonRecord']))
    expected_inventory, managed, comparison, expected_paired = check.expected(refresh=False)
    for key in ('sourceScopes', 'requiredDecisionIds', 'decisions', 'managedFirstRecord',
                'sourceComparisonRecord', 'pairedRecord', 'requiredOriginalScopeBindings'):
        require(inventory[key] == expected_inventory[key], 'ORIGINAL_COVERAGE_CANONICAL_SCOPE_CHANGED')
    require(actual_managed == managed
            and actual_comparison == comparison
            and paired == expected_paired, 'ORIGINAL_COVERAGE_CANONICAL_RECORD_CHANGED')
    check.admission(refresh=True)
    check.hashes.finish()
    return True


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--contract', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(OriginalCoverage(args.root, args.contract).assemble()))
