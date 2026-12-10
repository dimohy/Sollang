"""Register already qualified expression and ownership scopes on the current pair."""
import argparse
import json
from pathlib import Path

from phase_expression_coverage import CORE, RECORDS, responsibility_partition
from phase_requalified_coverage import RequalifiedCoverage
from phase_responsibility_coverage import partition
from source_phase_context import authority, source_sets, validate_build
from verification_focused_proof import closed_processes
from verification_observations import InputSnapshot, read, require


ROOT = Path(__file__).resolve().parent.parent
MODEL = 'retained-current-phase-responsibilities-v1'
COUNTS = {'expression-lowering': (24, 12), 'ownership': (57, 31)}
CLOCK_INPUTS = {'selfhost/windows_linker.slg', 'tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.slg'}


class RetainedCoverage(RequalifiedCoverage):
    def __init__(self, root, contract):
        self.root = Path(root).resolve()
        self.hashes = InputSnapshot()
        self.path = self.local(contract)
        self.hashes.hash(self.path)
        self.contract = read(self.path)
        self.phase = self.contract['phase']
        require(self.contract['schemaVersion'] == 1 and self.phase in COUNTS
                and self.contract['executionEvidenceModel'] == MODEL, 'RETAINED_PHASE_CONTRACT')

    def original_records(self, inventory):
        refs = self.contract['originalRecords']
        managed, compared, paired = (self.linked(refs[k]) for k in RECORDS)
        ids = inventory['requiredDecisionIds']
        require(compared['status'] == 'compared' and compared['phase'] == self.phase
                and compared['decisions'] == inventory['decisions']
                and compared['managedFirstRecord'] == refs['managedFirstRecord']
                and paired['sourceComparisonRecord'] == refs['sourceComparisonRecord']
                and paired['sourceHashesStart'] == paired['sourceHashesEnd'] == compared['sourceHashes'],
                'RETAINED_PHASE_HISTORICAL_COMPARISON')
        for observation in (managed, paired):
            authority.phase_terminal_success(observation)
            require(observation['status'] == 'passed' and observation['phase'] == self.phase
                    and observation['mode'] == 'phase-exhaustive' and observation['inputStable'] is True
                    and observation['completed'] == observation['total'] == len(observation['cases']) == len(ids)
                    and observation['decisionIds'] == ids
                    and [row['id'] for row in observation['cases'] if row['status'] == 'passed'] == ids,
                    'RETAINED_PHASE_ORIGINAL_RECORD_SCOPE')
        contract = self.linked(paired['executionInputs']['contract'])
        index = self.linked(contract['bindingIndex'])
        units = {row['decisionId']: row for row in index['units']}
        source_ids = self.linked(self.contract['namedSources'])['decisionIds']
        if self.phase == 'expression-lowering':
            responsibility_partition(inventory, index['units'])
        else:
            partition({**inventory, 'phase': self.phase}, index['units'], source_ids, supported=COUNTS)
        require(all(case['originalScopeBinding'] == units[case['id']] for case in paired['cases']),
                'RETAINED_PHASE_ORIGINAL_EVIDENCE_BINDING')
        return units

    def compatible_source_epoch(self, phase_sources, binaries):
        context_ref = self.contract['verifiedSourceContext']
        context = self.linked(context_ref)
        prior_inventory = self.linked(context['inventory'])
        inventory = self.contract['inventory']
        require(context['phase'] == self.phase and all(inventory[k] == prior_inventory[k] for k in CORE)
                and set(context['buildViews']) == {'managed', 'selfhost'},
                'RETAINED_PHASE_VERIFIED_CONTEXT')
        prior = {}
        for side, ref in context['buildViews'].items():
            prior[side] = self.linked(ref)
            validate_build(self.root, self.phase, side, prior[side], phase_sources[side])
        require(prior['managed']['binary']['sha256'] == binaries['managed']['sha256'],
                'RETAINED_PHASE_MANAGED_BINARY_CHANGED')
        old = self.linked(prior['selfhost']['actualBuildRecord'])
        new = self.linked({'path': binaries['selfhost']['buildRecord'],
                           'sha256': binaries['selfhost']['buildRecordSha256']})
        current_birth = self.linked(new['actualBuildRecord'])
        require(old['inputsStable'] is True and old['inputHashesStart'] == old['inputHashesEnd']
                and old['compilerSha256'] == prior['selfhost']['binary']['sha256']
                and current_birth['inputsStable'] is True and current_birth['processesStopped'] is True
                and current_birth['inputHashesStart'] == current_birth['inputHashesEnd']
                and current_birth['compilerSha256'] == binaries['selfhost']['sha256'],
                'RETAINED_PHASE_DEPENDENCY_BUILD')

        def compiler_source_pins(record):
            pins = {}
            for name, sha in record['inputHashesStart'].items():
                path = Path(name).resolve()
                if not path.is_relative_to(self.root):
                    continue
                rel = path.relative_to(self.root).as_posix()
                if rel.startswith(('src/', 'selfhost/', 'stdlib/', 'syntax/')) or rel in CLOCK_INPUTS:
                    pins[rel] = sha
            return pins

        before, after = map(compiler_source_pins, (old, current_birth))
        require(before.keys() == after.keys() and len(after) >= 500
                and {name for name in after if before[name] != after[name]} == CLOCK_INPUTS,
                'RETAINED_PHASE_DEPENDENCY_CHANGED')
        clock = self.linked(self.contract['clockRequalification'])
        changes = {r['currentSource']['path']: r for r in clock['changedDecisionScopes']}
        require(set(changes) == CLOCK_INPUTS, 'RETAINED_PHASE_CLOCK_SCOPE')
        for name, item in changes.items():
            require(self.reference(name) == item['currentSource']
                    and item['priorSource']['sha256'] == before[name]
                    and item['currentSource']['sha256'] == after[name]
                    and self.reference(item['priorSource']['path']) == item['priorSource']
                    and item['functionBodiesChanged'] == 0, 'RETAINED_PHASE_CLOCK_SOURCE')
        frozen = self.linked(self.contract['currentFrozenQualification'])
        require(frozen['status'] == 'verified-frozen-execution-identity-reuse'
                and frozen['completed'] == frozen['total'] == 2708
                and frozen['currentExecutable']['sha256'] == binaries['selfhost']['sha256']
                and frozen['managedCompilerSha256'] == binaries['managed']['sha256'],
                'RETAINED_PHASE_CURRENT_FROZEN_COVERAGE')

    def named_source_coverage(self, phase_sources, units):
        named = self.linked(self.contract['namedSources'])
        count, named_count = COUNTS[self.phase]
        ids = {i for i, u in units.items() if u['kind'] == 'original-named-source-registration'}
        rows = named['rows']
        require(named['status'] == 'verified-original-named-source-registrations-not-phase-admission'
                and named['phase'] == self.phase and named['currentSourceContext'] == self.contract['verifiedSourceContext']
                and named['completed'] == named['total'] == len(rows) == named_count
                and named['totalPhaseResponsibilities'] == count
                and set(named['decisionIds']) == {row['decisionId'] for row in rows} == ids,
                'RETAINED_PHASE_NAMED_SOURCE_SCOPE')
        combined = phase_sources['managed'] | phase_sources['selfhost']
        for row in rows:
            require(row['status'] == 'verified-current-original-named-source-registration'
                    and bool(row['sourceHashes'])
                    and row['sourceHashes'].items() <= combined.items(),
                    'RETAINED_PHASE_NAMED_SOURCE_DRIFT')
            self.linked(row['originalDeclaration'])
        return ids

    def expression_observations(self, report, units, source_ids, binaries):
        retained = self.linked(self.contract['expressionOriginalRuntime'])
        require(retained['status'] == 'verified-original-closed-scopes-and-recent-direct-evidence'
                and retained['completed'] == retained['total'] == 12
                and {r['decisionId'] for r in retained['runtimeScopes']} == units.keys() - source_ids,
                'RETAINED_PHASE_EXPRESSION_ORIGINAL_RUNTIME')
        for row in retained['runtimeScopes']:
            require(row['originalBinding'] == units[row['decisionId']]['proof'],
                    'RETAINED_PHASE_EXPRESSION_RUNTIME_BINDING')
            self.linked(row['originalBinding'])
            self.linked(row['recentScopeProof'])
        scope = report['caseScope']
        require(len(scope) == len(units) and {row['id'] for row in scope if row['status'] == 'passed'} == set(units)
                and report['borrowedEnumUserApprovedStructurePassed'] is True,
                'RETAINED_PHASE_EXPRESSION_CASE_SCOPE')
        cases = self.linked(report['latestPairedRuntimeControls'])
        require(cases['status'] == 'paired-focused-original-runtime-shapes-passed'
                and cases['completed'] == cases['total'] == 30
                and set(cases['decisionIds']) == units.keys() - source_ids,
                'RETAINED_PHASE_EXPRESSION_PAIRED_CASE_SCOPE')
        for profile in cases['profiles']:
            for item in profile['executions']:
                observed = self.linked(item['record'])
                require(observed['status'] == 'passed' and observed['inputsStable'] is True
                        and observed['processesStopped'] is True
                        and observed['completed'] == observed['total'] == item['caseCount'],
                        'RETAINED_PHASE_EXPRESSION_PAIRED_CASE')
        ref = self.contract['borrowedEnumCurrent']
        structure = self.linked(ref)
        require(structure['status'] == 'passed' and structure['completed'] == structure['total'] == 4
                and structure['criterion'] == 'user-approved-four-phase-structure'
                and structure['originalExactOutputPassed'] is False
                and structure['comparedCompiler']['sha256'] == binaries['selfhost']['sha256']
                and all(row['passed'] is True and row['structures'] == 3 for row in structure['cases'])
                and len(closed_processes(structure, self.local(ref['path']), self.hashes)) == 5,
                'RETAINED_PHASE_BORROWED_ENUM_STRUCTURE')

    def ownership_observations(self, report, units, source_ids):
        require(report['pendingDecisionIds'] == [] and set(report['verifiedDecisionIds']) == set(units)
                and report['sourceRegistration']['receipt'] == self.contract['namedSources'],
                'RETAINED_PHASE_OWNERSHIP_RESPONSIBILITIES')
        origin = self.linked(report['originalScope'])
        require({x['decisionId']: x for x in origin['units']} == units,
                'RETAINED_PHASE_OWNERSHIP_ORIGINAL_BINDING')
        runtime = report['runtimeOrObserver']
        require(runtime['completed'] == runtime['total'] == len(units.keys() - source_ids) == 26,
                'RETAINED_PHASE_OWNERSHIP_RUNTIME_SCOPE')
        for key, count in (('directOwnedIndex', 20), ('indexedOwnedIndex', 19),
                           ('partialFieldPositive', 10), ('partialFieldRejected', 3)):
            group = runtime[key]
            expected = group['caseIds']
            require(group['completedPaired'] == group['totalPaired'] == len(expected) == count,
                    'RETAINED_PHASE_OWNERSHIP_FOCUSED_SCOPE')
            self.linked(group['sourceComparison'])
            for side in ('managed', 'native'):
                observed = self.linked(group[side])
                cases = observed['cases']
                observed_ids = [x['id'] for x in cases if x.get('passed') is True or x.get('status') == 'passed']
                require(observed_ids == expected and len(cases) == count,
                        'RETAINED_PHASE_OWNERSHIP_FOCUSED_RECORD')
        for key, count, field in (('existingExpressionReuse', 7, 'bindings'),
                                  ('typeReadonlyCaptureBinding', 7, 'rows'),
                                  ('registryBinding', 4, 'decisions'), ('genericBinding', 5, 'rows')):
            value = self.linked(runtime[key])
            ids = {x['decisionId'] for x in value[field]}
            require(value['completed'] == value['total'] == len(ids) == count
                    and ids <= units.keys() - source_ids, 'RETAINED_PHASE_OWNERSHIP_OBSERVER_SCOPE')

    def expected(self):
        inventory = self.contract['inventory']
        registry = read(self.root / 'scripts/contracts/structural-parity-detail.json')
        current = next(r['decisionInventory'] for r in registry['phaseProgress'] if r['phase'] == self.phase)
        require(all(current[k] == inventory[k] for k in CORE), 'RETAINED_PHASE_DECISION_CHANGED')
        units = self.original_records(inventory)
        _, sources = source_sets(self.root, self.phase, inventory)
        combined = sources['managed'] | sources['selfhost']
        for name, sha in combined.items():
            require(self.reference(name)['sha256'] == sha, 'RETAINED_PHASE_CURRENT_SOURCE_CHANGED')
        build_views = self.contract['buildViews']
        require(build_views.keys() == sources.keys(), 'RETAINED_PHASE_BUILD_SIDES')
        binaries = {}
        for side, ref in build_views.items():
            build = self.linked(ref)
            validate_build(self.root, self.phase, side, build, sources[side])
            binaries[side] = {**build['binary'], 'buildRecord': ref['path'], 'buildRecordSha256': ref['sha256']}
        self.compatible_source_epoch(sources, binaries)
        source_ids = self.named_source_coverage(sources, units)
        report = self.linked(self.contract['individualQualification'])
        ids = inventory['requiredDecisionIds']
        require(report['phase'] == self.phase and report['completed'] == report['total'] == len(ids),
                'RETAINED_PHASE_INDIVIDUAL_QUALIFICATION')
        if self.phase == 'expression-lowering':
            self.expression_observations(report, units, source_ids, binaries)
        else:
            self.ownership_observations(report, units, source_ids)
        common = {'schemaVersion': 1, 'status': 'passed', 'phase': self.phase, 'mode': 'phase-exhaustive',
                  'executionEvidenceModel': MODEL, 'completed': len(ids), 'total': len(ids), 'decisionIds': ids,
                  'cases': [{'id': i, 'decisionIds': [i], 'status': 'passed', 'originalScopeBinding': units[i]} for i in ids],
                  'inputStable': True, 'exitCode': 0, 'failureIds': [], 'orphanProcessIds': [], 'canceled': False,
                  'executionInputs': {'runner': self.reference(__file__), 'contract': self.reference(self.path)},
                  'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}
        managed = {**common, 'compilerBinaries': {'managed': binaries['managed']},
                   'sourceHashesStart': sources['managed'], 'sourceHashesEnd': sources['managed']}
        comparison = {'schemaVersion': 1, 'status': 'compared', 'phase': self.phase,
                      'sourceHashes': combined, 'decisions': inventory['decisions']}
        paired = {**common, 'compilerBinaries': binaries, 'sourceHashesStart': combined, 'sourceHashesEnd': combined}
        return inventory, managed, comparison, paired


def validate_canonical(root, inventory):
    paired = read(root / inventory['pairedRecord'])
    coverage = RetainedCoverage(root, paired['executionInputs']['contract']['path'])
    require(all(inventory[k] == coverage.contract['inventory'][k] for k in CORE + RECORDS),
            'RETAINED_PHASE_CANONICAL_SCOPE')
    return coverage.register(assemble=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--assemble', action='store_true')
    args = parser.parse_args()
    print(json.dumps(RetainedCoverage(ROOT, args.contract).register(assemble=args.assemble)))
