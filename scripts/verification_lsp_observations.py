"""Admit complete original LSP observations without starting a server."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

from source_phase_context import authority
from verification_json_records import write_json_atomic
from verification_lsp_sessions import ROOT, WRAPPER, SessionReview, check_response, exact_json
from verification_observations import InputSnapshot, require


def closed(process, budget):
    require(type(process.get('exit')) is int and process['exit'] == 0
            and process.get('shutdownConfirmed') is True
            and process.get('naturalShutdownObservation', {}).get('outcome') == 'drained', 'LSP_OBSERVATION_NOT_CLOSED')
    start, end = [datetime.fromisoformat(process[k]) for k in ('startedAtUtc', 'finishedAtUtc')]
    require(start.tzinfo is not None and end.tzinfo is not None
            and 0 <= (end-start).total_seconds() <= budget, 'LSP_OBSERVATION_BUDGET')


class _InventorySnapshotReview(SessionReview):
    """Use an explicit original inventory after unrelated phase publication.

    The exact original bytes and the entire current type inventory must agree.
    This only relocates that one historical input; every other input, source,
    compiler, stream and original session still uses its existing checks.
    """
    def __init__(self, root, contract_path, snapshot):
        super().__init__(root, contract_path)
        self.inventory_reference = self.contract['sourceInventory']
        self.inventory_path = self.local(self.inventory_reference['path'])
        require(self.inventory_path == self.root/'scripts/contracts/structural-parity-detail.json',
                'LSP_INVENTORY_REUSE_SCOPE')
        self.inventory_snapshot = self.local(snapshot)
        require(self.inventory_snapshot.is_relative_to(self.root/'artifacts/verification'),
                'LSP_INVENTORY_SNAPSHOT_BOUNDARY')
        digest = self.hashes.hash(self.inventory_snapshot)
        require(digest == self.inventory_reference['sha256'].upper(), 'LSP_INVENTORY_SNAPSHOT_CHANGED')
        current_digest = self.hashes.hash(self.inventory_path)
        original = json.loads(self.inventory_snapshot.read_bytes())
        current = json.loads(self.inventory_path.read_bytes())
        def type_inventory(value):
            rows = [row['decisionInventory'] for row in value['phaseProgress']
                    if row['phase'] == 'type-commit']
            require(len(rows) == 1, 'LSP_INVENTORY_TYPE_SCOPE')
            return rows[0]
        require(exact_json(type_inventory(original), type_inventory(current)),
                'LSP_INVENTORY_TYPE_CHANGED')
        self.inventory_reuse = {
            'phase': 'type-commit', 'originalInventory': self.inventory_reference,
            'snapshot': {'path': self.inventory_snapshot.relative_to(self.root).as_posix(), 'sha256': digest},
            'currentInventory': {'path': self.inventory_path.relative_to(self.root).as_posix(),
                                 'sha256': current_digest},
            'currentTypeInventoryUnchanged': True, 'newRuntimeExecutions': 0}

    def linked(self, ref):
        if ref == self.inventory_reference:
            require(self.hashes.hash(self.inventory_snapshot) == ref['sha256'].upper(),
                    'LSP_INVENTORY_SNAPSHOT_CHANGED')
            return self.inventory_snapshot
        return super().linked(ref)

    def inventory_input(self, name, digest):
        if self.local(name) != self.inventory_path:
            return None
        require(digest.upper() == self.inventory_reference['sha256'].upper(),
                'LSP_INVENTORY_INPUT_CHANGED')
        return self.inventory_snapshot


def admit(path, root=ROOT, *, source_inventory_snapshot=None):
    root, path = Path(root).resolve(), Path(path).resolve()
    require(path.is_relative_to(root), 'LSP_OBSERVATION_BOUNDARY')
    hashes = InputSnapshot()
    hashes.hash(path)
    saved = json.loads(path.read_bytes())
    require(saved.get('status') == 'passed' and saved.get('inputsStable') is True
            and saved.get('processesStopped') is True, 'LSP_OBSERVATION_PARENT_NOT_PASSED')
    ref = saved['contract']
    contract_path = root/ref['path']
    require(hashes.hash(contract_path) == ref['sha256'], 'LSP_OBSERVATION_CONTRACT_CHANGED')
    review = (SessionReview(root, contract_path) if source_inventory_snapshot is None
              else _InventorySnapshotReview(root, contract_path, source_inventory_snapshot))
    review.preflight()
    for name, digest in saved['inputHashes'].items():
        target = Path(name)
        if target.is_relative_to(root):
            relocated = (review.inventory_input(name, digest)
                         if source_inventory_snapshot is not None else None)
            target = relocated if relocated is not None else authority.phase_input_file(root, name, digest)
        require(hashes.hash(target) == digest, 'LSP_OBSERVATION_INPUT_CHANGED')
    sessions = review.contract['sessions']
    require(type(saved.get('completed')) is int and type(saved.get('total')) is int
            and saved['completed'] == saved['total'] == len(sessions)*2
            and len(saved['processes']) == len(sessions)*2+2, 'LSP_OBSERVATION_SCOPE')
    cursor, rows, initializations, versions = 0, [], {}, {}
    def streams(process, budget):
        closed(process, budget)
        values = {}
        for stream in ('stdout', 'stderr'):
            p = Path(process[stream+'Path']).resolve()
            require(p.is_relative_to(path.parent) and hashes.hash(p) == process[stream+'Sha256'],
                    'LSP_OBSERVATION_STREAM_CHANGED')
            values[stream] = p.read_bytes()
        require(not values['stderr'], 'LSP_OBSERVATION_STDERR')
        return values['stdout']
    for side in ('managed', 'native'):
        compiler = str(review.local(review.contract['compilers'][side]['path']))
        process = saved['processes'][cursor]
        require(process['command'] == [compiler, '--version'], 'LSP_OBSERVATION_VERSION_COMMAND')
        match = re.fullmatch(rb'Sollang (\d+\.\d+\.\d+)\s*', streams(process, 20))
        require(match is not None, 'LSP_OBSERVATION_VERSION')
        version = versions[side] = match.group(1).decode('ascii')
        cursor += 1
        for session in sessions:
            process = saved['processes'][cursor]
            command = process['command']
            require(Path(command[0]).name.lower() in ('python', 'python.exe', 'python3', 'python3.exe')
                    and command[1:] == ['-c', WRAPPER, compiler, str(review.linked(session['input']))],
                    'LSP_OBSERVATION_COMMAND')
            initial = check_response(session, streams(process, 125), version)
            if side == 'managed':
                initializations[session['id']] = initial
            else:
                require(exact_json(initializations[session['id']], initial), 'LSP_OBSERVATION_INITIALIZE_PARITY')
            rows.append({'side': side, 'sessionId': session['id'], 'status': 'passed',
                         'cases': [c['id'] for c in session['cases']], 'processIndex': cursor})
            cursor += 1
    count = sum(len(row['cases']) for row in rows)
    require(saved['rows'] == rows and versions == saved['versions']
            and versions['managed'] == versions['native']
            and saved['diagnosticCompleted'] == saved['diagnosticTotal'] == count,
            'LSP_OBSERVATION_RECORDED_SCOPE_CHANGED')
    hashes.finish()
    review.hashes.finish()
    result = {'schemaVersion': 1, 'status': 'verified-original-lsp-sessions-read-only',
            'completed': count, 'total': count, 'sessions': len(rows),
            'record': {'path': path.relative_to(root).as_posix(), 'sha256': hashes.hash(path)},
            'contract': ref, 'newCompilerInvocations': 0, 'phaseCompletionCredit': 0}
    if source_inventory_snapshot is not None:
        result['sourceInventoryReuse'] = review.inventory_reuse
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-inventory-snapshot', type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), 'LSP_OBSERVATION_OUTPUT_EXISTS')
    result = admit(args.record, source_inventory_snapshot=args.source_inventory_snapshot)
    write_json_atomic(args.output, result)
    print(json.dumps(result))
