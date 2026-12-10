"""Recover original case-contract candidates without executing or accepting them.

One reader serves every remaining phase. Shared references are read once, and
retired JSON is authenticated by the preserved-file manifest. Discovery never
replaces semantic scope review or current observation admission.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import zipfile

from source_phase_context import authority, source_sets
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, require

ROOT = Path(__file__).resolve().parent.parent


class OriginalJsonStore:
    def __init__(self, root, aliases=()):
        self.root = Path(root).resolve()
        self.prefixes = [self.root.as_posix(), *aliases]
        self.hashes = InputSnapshot()
        self.cache = {}
        self.archive = None
        self.catalog = {}
        self.archive_reads = 0
        self.preserved_json = {}

    def relative(self, name):
        name = str(name).replace('\\', '/')
        for prefix in self.prefixes:
            prefix = prefix.rstrip('/')
            if name.lower().startswith(prefix.lower() + '/'):
                name = name[len(prefix)+1:]
                break
        path = PurePosixPath(name)
        if path.is_absolute() or ':' in name:
            # Keep the original identity of JSON evidence in an already owned
            # artifact root. It is not an alias for source inside this repo.
            require('..' not in path.parts and path.suffix.lower() == '.json',
                    'INTAKE_REFERENCE_BOUNDARY')
            preserved = self.preserved_json.get(Path(name).as_posix().lower())
            if preserved is not None:
                return preserved['original']
            try:
                owned = authority.phase_path(self.root, name)
            except ValueError:
                raise ValueError('VERIFICATION_OBSERVATION_INTAKE_REFERENCE_BOUNDARY') from None
            require(not owned.is_relative_to(self.root), 'INTAKE_REFERENCE_BOUNDARY')
            return owned.as_posix()
        require(not path.is_absolute() and ':' not in name and '..' not in path.parts
                and bool(path.parts), 'INTAKE_REFERENCE_BOUNDARY')
        return path.as_posix()

    def linked(self, reference):
        return self.get(reference['path'], reference['sha256'])[0]

    def attach_preserved_json(self, reference):
        """Read explicitly preserved JSON, never follow a denied junction."""
        from completed_artifact_plan import allowed_roots
        manifest = self.linked(reference)
        require(manifest.get('schemaVersion') == 1 and bool(manifest.get('files')),
                'INTAKE_PRESERVED_JSON_SCHEMA')
        boundaries = allowed_roots(self.root)
        if os.name == 'nt' and os.environ.get('LOCALAPPDATA'):
            # The original path is only a lookup key. Older records may use the
            # configured spelling while the artifact boundary uses its physical path.
            boundaries.append(Path(os.path.abspath(os.environ['LOCALAPPDATA'])) / 'Sollang')
        records = {}
        for row in manifest['files']:
            original = row['original'].replace('\\', '/')
            require('..' not in PurePosixPath(original).parts
                    and Path(original).is_absolute() and Path(original).suffix.lower() == '.json',
                    'INTAKE_PRESERVED_JSON_ORIGINAL_BOUNDARY')
            path = Path(original)
            require(not path.is_relative_to(self.root)
                    and any(boundary in path.parents for boundary in boundaries),
                    'INTAKE_PRESERVED_JSON_ORIGINAL_BOUNDARY')
            current = authority.phase_local_file(self.root, row['current']['path'])
            require(current.is_relative_to(self.root/'artifacts/verification/archives')
                    and current.suffix.lower() == '.json'
                    and self.hashes.hash(current) == row['current']['sha256'].upper(),
                    'INTAKE_PRESERVED_JSON_BYTES_CHANGED')
            key = path.as_posix().lower()
            require(key not in records, 'INTAKE_DUPLICATE_PRESERVED_JSON')
            records[key] = {**row, 'original': path.as_posix()}
        self.preserved_json = records

    def attach_archive(self, contract):
        state = self.linked(contract['state'])
        require(state.get('status') == 'archive-verified'
                and self.relative(state['source']) == contract['retiredRoot'], 'INTAKE_ARCHIVE_SCOPE')
        manifest_path = authority.phase_local_file(self.root, contract['manifest']['path'])
        require(self.hashes.hash(manifest_path) == contract['manifest']['sha256'].upper(),
                'INTAKE_MANIFEST_CHANGED')
        with manifest_path.open(encoding='utf-8-sig') as stream:
            for line in stream:
                row = json.loads(line)
                if row['path'].endswith('.json'):
                    require(row['path'] not in self.catalog, 'INTAKE_DUPLICATE_ARCHIVE_ENTRY')
                    self.catalog[row['path']] = row
        self.retired = contract['retiredRoot'].rstrip('/')
        self.archive_path = authority.phase_local_file(self.root, contract['file'])
        self.archive_signature = self.hashes.signature(self.archive_path)
        require(self.archive_path.stat().st_size == state['archiveBytes'], 'INTAKE_ARCHIVE_SIZE_CHANGED')
        self.archive = zipfile.ZipFile(self.archive_path)

    def get(self, name, expected=None):
        relative = self.relative(name)
        if relative not in self.cache:
            preserved = self.preserved_json.get(relative.lower())
            path = (authority.phase_local_file(self.root, preserved['current']['path'])
                    if preserved else authority.phase_path(self.root, relative))
            if path.is_file():
                digest = self.hashes.hash(path)
                data = path.read_bytes()
                require(hashlib.sha256(data).hexdigest().upper() == digest, 'INTAKE_READ_CHANGED')
                reference = {'path': relative, 'sha256': digest}
                if preserved:
                    require(digest == preserved['current']['sha256'].upper(),
                            'INTAKE_PRESERVED_JSON_BYTES_CHANGED')
                    reference['preservedAt'] = preserved['current']
            else:
                if self.archive is None or not relative.startswith(self.retired + '/'):
                    raise FileNotFoundError(relative)
                entry = relative[len(self.retired)+1:]
                if entry not in self.catalog:
                    raise FileNotFoundError(relative)
                original = self.catalog[entry]
                data = self.archive.read(entry)
                digest = hashlib.sha256(data).hexdigest().upper()
                require(digest == original['sha256'].upper() and len(data) == original['bytes'],
                        'INTAKE_ARCHIVED_BYTES_CHANGED')
                reference = {'archive': self.archive_path.relative_to(self.root).as_posix(),
                             'entry': entry, 'sha256': digest, 'logicalPath': relative}
                self.archive_reads += 1
            self.cache[relative] = json.loads(data), reference
        value, reference = self.cache[relative]
        require(expected is None or reference['sha256'] == expected.upper(), 'INTAKE_PIN_CHANGED')
        return value, reference

    def finish(self):
        self.hashes.finish()
        if self.archive is not None:
            require(self.hashes.signature(self.archive_path) == self.archive_signature,
                    'INTAKE_ARCHIVE_CHANGED_DURING_READ')

    def close(self):
        if self.archive is not None:
            self.archive.close()


def json_links(value, pointer='', historical=False):
    """Only explicit repository JSON references; prose and source names are not routes."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ('managedSources', 'selfhostSources', 'supportingSources'):
                continue
            yield from json_links(child, pointer+'/'+str(key), historical or bool(
                re.search('previous|prior|historical', str(key), re.I)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from json_links(child, pointer+'/'+str(index), historical)
    elif isinstance(value, str) and value.endswith('.json'):
        normalized = value.replace('\\', '/')
        if normalized.startswith(('artifacts/', 'scripts/contracts/')) or re.match(r'^[A-Za-z]:/', normalized):
            yield {'path': value, 'pointer': pointer, 'historical': historical}


def contract_cases(value):
    return value.get('cases') if isinstance(value, dict) else value if isinstance(value, list) else None


def case_ids(value):
    cases = contract_cases(value)
    if not isinstance(cases, list) or not cases or not all(isinstance(c, dict) for c in cases):
        return None
    ids = [c.get('id') for c in cases]
    return ids if all(isinstance(i, str) and i for i in ids) and len(set(ids)) == len(ids) else None


def contract_shape(value):
    """Classify known expectations; unfamiliar schemas remain explicit candidates."""
    if case_ids(value) is None or isinstance(value, dict) and any(k in value for k in (
            'status', 'inputHashes', 'completed', 'processes', 'generatedOutputHashes')):
        return None
    cases = contract_cases(value)
    if all(isinstance(c.get('source'), str) and type(c.get('exit')) is int
           and isinstance(c.get('stderr'), str) for c in cases):
        return 'generic-compile-run' if isinstance(value, dict) else 'bare-compile-run-case-array'
    if all('fixture' in c and 'expectedStages' in c for c in cases):
        return 'phase-stage-contract'
    return 'unclassified-pinned-case-contract'


class PhaseIntake:
    def __init__(self, root, contract_path):
        self.root = Path(root).resolve()
        path = authority.phase_local_file(self.root, contract_path)
        contract = json.loads(path.read_text(encoding='utf-8-sig'))
        require(contract.get('schemaVersion') == 1 and bool(contract.get('phases'))
                and len(set(contract['phases'])) == len(contract['phases']), 'INTAKE_CONTRACT_SCHEMA')
        self.contract = contract
        self.store = OriginalJsonStore(root, contract.get('historicalRootAliases', []))
        self.store.hashes.hash(path)
        self.inventory = self.store.linked(contract['sourceInventory'])
        self.routes = self.store.linked(contract['historicalRoutes'])
        self.store.attach_archive(contract['archive'])
        if contract.get('preservedExternalJson') is not None:
            self.store.attach_preserved_json(contract['preservedExternalJson'])
        self.records = {}
        self.unavailable = {}
        self.contracts = {}

    def inspect(self, name):
        relative = self.store.relative(name)
        if relative in self.records or relative in self.unavailable:
            return
        try:
            value, ref = self.store.get(name)
        except FileNotFoundError:
            self.unavailable[relative] = {'path': relative, 'reason': 'original-json-not-preserved-or-unavailable'}
            return
        ids = case_ids(value)
        result = {'reference': ref, 'jsonKind': type(value).__name__,
                  'producerStatus': value.get('status') if isinstance(value, dict) else None, 'orderedCaseIds': ids,
                  'contracts': [], 'unavailablePinnedJson': [], 'externalPinnedJson': []}
        shape = contract_shape(value)
        if shape is not None:
            result['contracts'].append(self.add_contract(relative, value, ref, shape))
        # Pinned contracts are discovered from actual producer input identities,
        # not similar filenames, case names or a convenient positive subset.
        if ids:
            for original, digest in (value.get('inputHashes', {}) if isinstance(value, dict) else {}).items():
                if not original.endswith('.json'):
                    continue
                try:
                    input_name = self.store.relative(original)
                except ValueError:
                    normalized = original.replace('\\', '/')
                    if '..' in PurePosixPath(normalized).parts or not re.match(r'^[A-Za-z]:/|^/', normalized):
                        raise
                    result['externalPinnedJson'].append({'path': original, 'sha256': digest})
                    continue
                try:
                    candidate, candidate_ref = self.store.get(input_name, digest)
                except FileNotFoundError:
                    result['unavailablePinnedJson'].append({'path': input_name, 'sha256': digest})
                    continue
                except ValueError as error:
                    if str(error) != 'VERIFICATION_OBSERVATION_INTAKE_PIN_CHANGED':
                        raise
                    result['unavailablePinnedJson'].append({'path': input_name, 'sha256': digest,
                        'reason': 'original-input-hash-differs-from-current-bytes-no-replacement'})
                    continue
                shape = contract_shape(candidate)
                if shape is not None and case_ids(candidate) == ids:
                    result['contracts'].append(self.add_contract(input_name, candidate, candidate_ref, shape))
        result['contracts'] = list(dict.fromkeys(result['contracts']))
        self.records[relative] = result

    def add_contract(self, name, value, reference, shape):
        cases = contract_cases(value)
        self.contracts[name] = {'reference': reference, 'schema': shape,
            'orderedCaseIds': case_ids(value), 'caseCount': len(cases),
            'caseFieldSets': sorted({tuple(sorted(c)) for c in cases}),
            'profile': {k: v for k, v in value.items() if k not in ('cases', 'scope')} if isinstance(value, dict) else {},
            'claimsCurrentObservationsVerified': False}
        return name

    def run(self):
        rows = []
        current, _ = self.store.get('scripts/contracts/structural-parity-detail.json')
        historical = {(r['phase'], r['decisionId']): r for r in self.routes['rows']}
        for phase in self.contract['phases']:
            source = next(r for r in self.inventory['phaseProgress'] if r['phase'] == phase)
            inventory = source['decisionInventory']
            live = next(r['decisionInventory'] for r in current['phaseProgress'] if r['phase'] == phase)
            require(all(live[k] == inventory[k] for k in ('requiredDecisionIds', 'sourceScopes', 'decisions')),
                    'INTAKE_REQUIRED_SCOPE_CHANGED')
            primary, expanded = source_sets(self.root, phase, inventory)
            for sources in expanded.values():
                for name, digest in sources.items():
                    require(self.store.hashes.hash(self.root/name) == digest, 'INTAKE_SOURCE_CHANGED')
            decisions = []
            for decision in inventory['decisions']:
                prior = historical[(phase, decision['id'])]
                links = list(json_links(decision))
                links.extend({'path': c['path'], 'pointer': '/historical-intake-route', 'historical': True}
                             for c in prior['wholeContractCandidates'])
                direct = list(dict.fromkeys(self.store.relative(r['path']) for r in links))
                for name in direct:
                    self.inspect(name)
                # One explicit reference hop handles source comparisons and
                # qualification providers; input-pinned contracts are handled
                # separately by inspect, with exact whole ordered case IDs.
                linked = []
                for name in direct:
                    if name not in self.records:
                        continue
                    value, _ = self.store.get(name)
                    linked.extend(self.store.relative(r['path']) for r in json_links(value))
                linked = list(dict.fromkeys(linked))
                for name in linked:
                    self.inspect(name)
                names = list(dict.fromkeys(direct+linked))
                contracts = list(dict.fromkeys(c for name in names
                    for c in self.records.get(name, {}).get('contracts', [])))
                decisions.append({'id': decision['id'], 'directJson': direct, 'linkedJson': linked,
                    'contractCandidates': contracts, 'requiresSemanticScopeReview': True,
                    'originalScopeVerified': False, 'phaseCompletionCredit': 0})
            rows.append({'phase': phase, 'requiredDecisionIds': inventory['requiredDecisionIds'],
                'decisionCount': len(decisions), 'decisionsWithContractCandidates': sum(bool(r['contractCandidates']) for r in decisions),
                'decisions': decisions, 'primarySourceCounts': {s: len(v) for s, v in primary.items()},
                'sourceHashes': expanded, 'sourceReviewOnly': True})
        self.store.finish()
        return {'schemaVersion': 1, 'status': 'original-contract-candidates-not-scope-or-execution-acceptance',
            'observedAtUtc': datetime.now(timezone.utc).isoformat(), 'sourceInventory': self.contract['sourceInventory'],
            'historicalRoutes': self.contract['historicalRoutes'], 'phases': rows, 'records': self.records,
            'contractCandidates': self.contracts, 'unavailable': list(self.unavailable.values()),
            'uniqueJsonReads': len(self.store.cache), 'archivedJsonReads': self.store.archive_reads,
            'wholeArchiveRehashed': False, 'selectedArchiveEntriesCheckedAgainstPreservedManifest': True,
            'newCompilerInvocations': 0, 'currentObservationsAccepted': 0, 'phaseCompletionCredit': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = authority.phase_path(args.root.resolve(), args.output)
    require(not output.exists(), 'INTAKE_OUTPUT_EXISTS')
    review = PhaseIntake(args.root, args.contract)
    try:
        result = review.run()
        write_json_atomic(output, result)
        print(json.dumps({'status': result['status'], 'phases': [
            {k: p[k] for k in ('phase', 'decisionCount', 'decisionsWithContractCandidates')} for p in result['phases']],
            'uniqueJsonReads': result['uniqueJsonReads'], 'archivedJsonReads': result['archivedJsonReads'],
            'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}))
    finally:
        review.store.close()


if __name__ == '__main__':
    main()
