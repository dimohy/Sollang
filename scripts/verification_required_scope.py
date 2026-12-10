"""Check complete original semantic scope bindings before phase assembly.

Membership is a current review contract; it never retroactively changes the
contracts or hashes recorded by the original compiler executions.
"""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

from verification_observations import InputSnapshot, read, require

ROOT = Path(__file__).resolve().parent.parent


def phase_scope_preflight(root, contract, *, current_source_root=None, current_source_association=None):
    """Require the complete original scope before semantic phase assembly."""
    if contract.get('phase') != 'semantic-analysis':
        return None
    root = Path(root).resolve()
    ref = contract.get('requiredOriginalScopeBindings')
    require(isinstance(ref, dict) and set(ref) == {'path', 'sha256'},
            'SEMANTIC_PHASE_REQUIRED_SCOPE_MISSING')
    path = (root / ref['path']).resolve()
    hashes = InputSnapshot()
    require(path.is_relative_to(root) and hashes.hash(path) == ref['sha256'],
            'SEMANTIC_PHASE_REQUIRED_SCOPE_CHANGED')
    binding = read(path)
    require(contract.get('decisionIds') == [r['decisionId'] for r in binding['rows']],
            'SEMANTIC_PHASE_REQUIRED_DECISIONS_CHANGED')
    result = required_scope_bindings(path, root=root, current_source_root=current_source_root,
                                    current_source_association=current_source_association)
    hashes.finish()
    return result


def registered_source_worktree(archive_root, source_root):
    """A separate source root must be a worktree of the same project on the same drive."""
    require(source_root.anchor.casefold() == archive_root.anchor.casefold(),
            'REQUIRED_SCOPE_SOURCE_WORKTREE_BOUNDARY')
    result = subprocess.run(['git', '-C', str(archive_root), 'worktree', 'list', '--porcelain', '-z'],
                            capture_output=True, encoding='utf-8', timeout=15)
    worktrees = {Path(row.removeprefix('worktree ')).resolve() for row in result.stdout.split('\0')
                 if row.startswith('worktree ')}
    require(result.returncode == 0 and {archive_root, source_root} <= worktrees,
            'REQUIRED_SCOPE_SOURCE_WORKTREE_BOUNDARY')


def source_paths(association):
    rows = association['sources']
    paths = {row['source']: row['sha256'] for row in rows}
    require(len(paths) == len(rows), 'REQUIRED_SCOPE_DUPLICATE_SOURCE')
    return paths


def required_scope_bindings(path, *, root=ROOT, current_source_root=None, current_source_association=None):
    root = Path(root).resolve()
    hashes = InputSnapshot()
    path = Path(path).resolve()
    hashes.hash(path)
    binding = read(path)

    require((current_source_root is None) == (current_source_association is None),
            'REQUIRED_SCOPE_SOURCE_WORKTREE_INPUTS')
    source_root = root
    if current_source_root is not None:
        source_root = Path(current_source_root).resolve()
        registered_source_worktree(root, source_root)

    def linked(ref, *, current_evidence=False):
        p = (root / ref['path']).resolve()
        in_scope = p.is_relative_to(root) or (current_evidence and
                    p.is_relative_to(source_root / 'artifacts' / 'verification'))
        require(in_scope and hashes.hash(p) == ref['sha256'], 'REQUIRED_SCOPE_REFERENCE_CHANGED')
        return read(p)

    require(binding.get('schemaVersion') == 1 and binding.get('phase') == 'semantic-analysis'
            and binding.get('phaseCompletionCredit') == 0, 'REQUIRED_SCOPE_CANNOT_PROMOTE_PHASE')
    source = linked(binding['sourceInventory'])
    def inventory(value):
        if isinstance(value, dict):
            if value.get('phase') == 'semantic-analysis':
                return value['decisionInventory']
            for child in value.values():
                found = inventory(child)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = inventory(child)
                if found is not None:
                    return found
        return None

    source = inventory(source)
    require(source is not None, 'REQUIRED_SCOPE_NO_SOURCE_INVENTORY')
    original = linked(binding['fullOriginalIntake'])
    specialized = linked(binding['specializedIntake'])
    references = linked(binding['directReferenceInventory'])
    admitted = linked(binding['directAdmissionIndex'], current_evidence=True)
    linked(binding['transitiveAdmission'])
    association = linked(binding['currentSourceAssociation'])
    require(association['sourceInventory'] == binding['sourceInventory'], 'REQUIRED_SCOPE_STALE_SOURCE_ASSOCIATION')
    original_paths = source_paths(association)
    current_paths = original_paths
    if current_source_root is not None:
        association_path = (source_root / current_source_association['path']).resolve()
        require(association_path.is_relative_to(source_root)
                and hashes.hash(association_path) == current_source_association['sha256'],
                'REQUIRED_SCOPE_CURRENT_SOURCE_ASSOCIATION_CHANGED')
        current_association = read(association_path)
        require(current_association['sourceInventory'] == binding['sourceInventory'],
                'REQUIRED_SCOPE_STALE_SOURCE_ASSOCIATION')
        current_paths = source_paths(current_association)
        require(current_paths.keys() == original_paths.keys(), 'REQUIRED_SCOPE_SOURCE_MEMBERSHIP_CHANGED')
    for name, expected_hash in current_paths.items():
        source_path = (source_root / name).resolve()
        require(source_path.is_relative_to(source_root) and source_path.relative_to(source_root).as_posix() == name,
                'REQUIRED_SCOPE_SOURCE_WORKTREE_BOUNDARY')
        require(hashes.hash(source_path) == expected_hash, 'REQUIRED_SCOPE_SOURCE_CHANGED')
    required = source['requiredDecisionIds']
    rows = binding['rows']
    require([r['decisionId'] for r in rows] == required
            and len(set(required)) == len(required) == binding['completed'] == binding['total'],
            'REQUIRED_SCOPE_DECISION_INVENTORY')
    fields = ('contract', 'contractReference', 'contractSha256', 'profile', 'caseIds', 'executionKeys', 'origin')
    # The intake preserves logical retired paths. Verify their original contract
    # bytes in the preserved archive, without recreating the deleted directory.
    with ExitStack() as stack:
        archives = {}
        signatures = {}
        for cohort in original['cohorts']:
            ref = cohort['contractReference']
            if 'archive' in ref:
                archive = (root / ref['archive']).resolve()
                require(archive.is_relative_to(root), 'REQUIRED_SCOPE_ARCHIVE_BOUNDARY')
                if archive not in archives:
                    signatures[archive] = hashes.signature(archive)
                    archives[archive] = stack.enter_context(zipfile.ZipFile(archive))
                data = archives[archive].read(ref['entry'])
                require(hashlib.sha256(data).hexdigest().upper() == cohort['contractSha256'],
                        'REQUIRED_SCOPE_ORIGINAL_CONTRACT_CHANGED')
                contract = json.loads(data)
            else:
                p = (root / ref['path']).resolve()
                require(p.is_relative_to(root) and hashes.hash(p) == cohort['contractSha256'],
                        'REQUIRED_SCOPE_ORIGINAL_CONTRACT_CHANGED')
                contract = read(p)
            require([c['id'] for c in contract['cases']] == cohort['caseIds'],
                    'REQUIRED_SCOPE_ORIGINAL_CASE_INVENTORY_CHANGED')
        require(all(hashes.signature(p) == old for p, old in signatures.items()),
                'REQUIRED_SCOPE_ARCHIVE_CHANGED_DURING_REVIEW')
    for row, decision in zip(rows, source['decisions']):
        did = row['decisionId']
        require(decision['id'] == did and row.get('wholeDecisionPromoted') is False
                and all(row[side + 'Sources'] == decision[side + 'Sources']
                        for side in ('managed', 'selfhost')), 'REQUIRED_SCOPE_DECISION_CHANGED')
        expected = [{key: c[key] for key in fields} for c in original['cohorts'] if did in c['decisionIds']]
        require(row['originalCohorts'] == expected, 'REQUIRED_SCOPE_ORIGINAL_COHORT_OMITTED_OR_CHANGED')
        provider_paths = [name for name, ids in specialized['qualificationProviders'].items() if did in ids]
        require([p['qualification']['path'] for p in row['specializedProviders']] == provider_paths,
                'REQUIRED_SCOPE_PROVIDER_OMITTED_OR_CHANGED')
        require(expected or provider_paths, 'REQUIRED_SCOPE_UNSUPPORTED_DECISION')
        for provider in row['specializedProviders']:
            linked(provider['qualification'])
            name = provider['qualification']['path']
            refs = [r for r in references['records'] if any(
                d['provider'] == name and did in d['decisionIds'] for d in r['declaredBy'])]
            expected_bindings = []
            for ref in refs:
                matches = [r for r in admitted['records'] if r['record'] == {
                    'path': ref['path'], 'sha256': ref['sha256']}]
                require(len(matches) == 1, 'REQUIRED_SCOPE_DIRECT_RECORD_NOT_ADMITTED')
                expected_bindings.append(matches[0])
                linked(matches[0]['record'])
                for proof in matches[0]['proofs']:
                    linked(proof, current_evidence=True)
            require(provider['directRecordBindings'] == expected_bindings,
                    'REQUIRED_SCOPE_DIRECT_BINDINGS_CHANGED')
    identity = {'path': path.relative_to(root).as_posix(), 'sha256': hashes.hash(path)}
    consumer = Path(__file__).resolve()
    consumer_identity = {'path': str(consumer), 'sha256': hashes.hash(consumer)}
    hashes.finish()
    result = {'schemaVersion': 1, 'status': 'verified-complete-original-scope-bindings',
            'completed': len(rows), 'total': len(required), 'phaseCompletionCredit': 0,
            'scopeBindings': identity, 'consumer': consumer_identity,
            'newCompilerInvocations': 0, 'meaning': 'Scope preflight only; formal phase evidence remains required.'}
    if current_source_root is not None:
        result['currentSourceRoot'] = str(source_root)
        result['currentSourceAssociation'] = current_source_association
    return result
