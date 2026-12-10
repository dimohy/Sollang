"""Replay and recheck complete original LSP sessions with the owned runner."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

from source_phase_context import authority, source_sets, validate_build
from verification_execution import VerificationExecution
from verification_observations import InputSnapshot, require

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = "import subprocess,sys; from pathlib import Path; r=subprocess.run([sys.argv[1],'language-server'],input=Path(sys.argv[2]).read_bytes(),capture_output=True,timeout=120); sys.stdout.buffer.write(r.stdout); sys.stderr.buffer.write(r.stderr); sys.exit(r.returncode)"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'LSP_DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def frames(data):
    result = []
    while data:
        marker = data.find(b'\r\n\r\n')
        require(marker >= 0, 'LSP_FRAME_HEADER')
        lengths = []
        for line in data[:marker].split(b'\r\n'):
            require(b':' in line, 'LSP_FRAME_HEADER')
            key, value = line.split(b':', 1)
            if key.lower() == b'content-length':
                lengths.append(value.strip())
        require(len(lengths) == 1 and lengths[0].isdigit(), 'LSP_FRAME_LENGTH')
        length = int(lengths[0])
        body = marker+4
        require(0 < length <= len(data)-body, 'LSP_FRAME_TRUNCATED')
        def invalid_constant(_):
            raise ValueError('LSP_NON_JSON_NUMBER')
        value = json.loads(data[body:body+length].decode('utf-8'),
                           object_pairs_hook=unique_object, parse_constant=invalid_constant)
        require(isinstance(value, dict), 'LSP_FRAME_NOT_OBJECT')
        result.append(value)
        data = data[body+length:]
    return result


def exact_json(actual, expected):
    return json.dumps(actual, sort_keys=True, ensure_ascii=False, separators=(',', ':')) == json.dumps(
        expected, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def check_response(session, data, version):
    replies = frames(data)
    require(len(replies) == len(session['cases'])+2, 'LSP_RESPONSE_COUNT')
    initial = replies[0]
    require(initial.get('jsonrpc') == '2.0' and exact_json(initial.get('id'), session['initializeId'])
            and 'error' not in initial and isinstance(initial.get('result'), dict), 'LSP_INITIALIZE')
    result = initial['result']
    require(isinstance(result.get('capabilities'), dict)
            and result.get('serverInfo', {}).get('version') == version, 'LSP_INITIALIZE_VERSION')
    for expected, reply in zip(session['cases'], replies[1:-1]):
        params = reply.get('params', {})
        require(reply.get('jsonrpc') == '2.0' and reply.get('method') == 'textDocument/publishDiagnostics'
                and params.get('uri') == expected['uri']
                and exact_json(params.get('diagnostics'), expected['expectedDiagnostics']),
                'LSP_ORIGINAL_DIAGNOSTIC:' + expected['id'])
    final = replies[-1]
    require(final.get('jsonrpc') == '2.0' and exact_json(final.get('id'), session['shutdownId'])
            and 'result' in final and final['result'] is None and 'error' not in final, 'LSP_SHUTDOWN')
    return initial


class SessionReview:
    def __init__(self, root, contract_path):
        self.root, self.hashes = Path(root).resolve(), InputSnapshot()
        self.contract_path = self.local(contract_path)
        self.hashes.hash(self.contract_path)
        self.contract = json.loads(self.contract_path.read_bytes())
        require(self.contract.get('schemaVersion') == 1 and self.contract.get('mode') == 'original-lsp-sessions'
                and self.contract.get('originalProcessWrapper') == WRAPPER
                and self.contract.get('originalSessionTimeoutSeconds') == 120, 'LSP_SESSION_CONTRACT')
        compilers = self.contract.get('compilers')
        require(isinstance(compilers, dict) and set(compilers) == {'managed', 'native'}, 'LSP_COMPILER_SIDES')
        # WRAPPER executes each path directly; a managed DLL needs a host
        # argument that this immutable original recipe does not provide.
        require(all(isinstance(ref, dict) and isinstance(ref.get('path'), str)
                    and ref['path'].strip() and Path(ref['path']).suffix.lower() != '.dll'
                    for ref in compilers.values()), 'LSP_DIRECT_COMPILER_EXECUTABLE')

    def local(self, name):
        path = authority.phase_path(self.root, name)
        require(path.is_relative_to(self.root), 'LSP_REFERENCE_BOUNDARY')
        return path

    def linked(self, ref):
        path = self.local(ref['path'])
        require(self.hashes.hash(path) == ref['sha256'].upper(), 'LSP_REFERENCE_CHANGED')
        return path

    def preflight(self):
        sessions = self.contract['sessions']
        require(bool(sessions) and len({s['id'] for s in sessions}) == len(sessions)
                and all(re.fullmatch('[A-Za-z0-9._-]+', s['id']) for s in sessions), 'LSP_SESSION_IDS')
        with ExitStack() as stack:
            archives, signatures = {}, {}
            def archived(ref):
                path = self.local(ref['archive'])
                if path not in archives:
                    signatures[path] = self.hashes.signature(path)
                    archives[path] = stack.enter_context(zipfile.ZipFile(path))
                data = archives[path].read(ref['entry'])
                require(hashlib.sha256(data).hexdigest().upper() == ref['sha256'].upper(), 'LSP_ORIGINAL_CHANGED')
                return data
            for session in sessions:
                path = self.linked(session['input'])
                data = path.read_bytes()
                require(data == archived(session['originalInput']), 'LSP_ORIGINAL_INPUT_CHANGED')
                original = json.loads(archived(session['originalResult']))
                require(original.get('status') == 'passed' and original.get('inputsStable') is True
                        and original.get('processesStopped') is True
                        and type(original.get('completed')) is int and type(original.get('total')) is int
                        and original['completed'] == original['total'] == len(session['cases'])
                        and all(c.get('passed') is True for c in original['cases']), 'LSP_ORIGINAL_NOT_CLOSED')
                require(len(original['processes']) == 1 and original['processes'][0]['command'][2] == WRAPPER,
                        'LSP_ORIGINAL_RECIPE_CHANGED')
                messages = frames(data)
                opened = [m['params']['textDocument'] for m in messages if m.get('method') == 'textDocument/didOpen']
                initialize = [m for m in messages if m.get('method') == 'initialize']
                shutdown = [m for m in messages if m.get('method') == 'shutdown']
                require(len(initialize) == len(shutdown) == 1
                        and initialize[0]['id'] == session['initializeId'] and shutdown[0]['id'] == session['shutdownId']
                        and len(opened) == len(session['cases']), 'LSP_ORIGINAL_SESSION_SHAPE')
                expected = [{'id': c['id'], 'uri': doc['uri'], 'expectedDiagnostics': c['expectedDiagnostics']}
                            for doc, c in zip(opened, original['cases'])]
                require(exact_json(expected, session['cases']), 'LSP_ORIGINAL_ORACLE_CHANGED')
            require(all(self.hashes.signature(p) == s for p, s in signatures.items()), 'LSP_ARCHIVE_CHANGED')
        for ref in [*self.contract['compilers'].values(), *self.contract['managedRuntime']]:
            self.linked(ref)
        inventory = json.loads(self.linked(self.contract['sourceInventory']).read_bytes())
        inventory = next(r['decisionInventory'] for r in inventory['phaseProgress'] if r['phase'] == 'type-commit')
        _, sources = source_sets(self.root, 'type-commit', inventory)
        for side, hashes in sources.items():
            for name, digest in hashes.items():
                require(self.hashes.hash(self.root/name) == digest, 'LSP_SOURCE_CHANGED')
            build = json.loads(self.linked(self.contract['buildViews'][side]).read_bytes())
            validate_build(self.root, 'type-commit', side, build, hashes)
            compiler = self.contract['compilers']['managed' if side == 'managed' else 'native']
            birth = json.loads(self.linked(build['actualBuildRecord']).read_bytes())
            require(birth['generatedOutputHashes'][str(self.local(compiler['path']))].upper() == compiler['sha256'],
                    'LSP_COMPILER_BIRTH_CHANGED')
        self.hashes.finish()


def execute(root, contract_path, output):
    review = SessionReview(root, contract_path)
    review.preflight()
    output = review.local(output)
    require(not output.exists(), 'LSP_OUTPUT_EXISTS')
    output.mkdir(parents=True)
    for path in (Path(__file__), Path(authority.__file__), ROOT/'scripts/source_phase_context.py',
                 ROOT/'scripts/verification_execution.py', ROOT/'scripts/verification_observations.py'):
        review.hashes.hash(path)
    pins = {str(p): digest for p, _, digest in review.hashes.files.values()}
    def sha(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()
    def stable():
        return all(Path(name).is_file() and sha(name) == digest for name, digest in pins.items())
    sessions = review.contract['sessions']
    result = {'schemaVersion': 1, 'status': 'running', 'scope': review.contract['scope'],
        'contract': {'path': review.contract_path.relative_to(root).as_posix(), 'sha256': sha(review.contract_path)},
        'completed': 0, 'total': 2*len(sessions), 'diagnosticCompleted': 0,
        'diagnosticTotal': 2*sum(len(s['cases']) for s in sessions), 'inputHashes': pins,
        'rows': [], 'versions': {}, 'newCompilerBuildInvocations': 0,
        'wholeDecisionCompletionCredit': 0, 'phaseCompletionCredit': 0,
        'startedAtUtc': datetime.now(timezone.utc).isoformat()}
    execution = VerificationExecution(root, output, result, stable, sha)
    error, initializations = None, {}
    try:
        for side in ('managed', 'native'):
            compiler = review.local(review.contract['compilers'][side]['path'])
            done = execution.run([str(compiler), '--version'], output/(side+'.version'), timeout=20)
            require(done.returncode == 0 and not done.stderr, 'LSP_VERSION_PROBE')
            match = re.fullmatch(r'Sollang (\d+\.\d+\.\d+)\s*', done.stdout)
            require(match is not None, 'LSP_VERSION_FORMAT')
            version = result['versions'][side] = match.group(1)
            if side == 'native':
                require(version == result['versions']['managed'], 'LSP_COMPILER_VERSION_PARITY')
            for session in sessions:
                prefix = output/(side+'.'+session['id'])
                command = [sys.executable, '-c', WRAPPER, str(compiler), str(review.linked(session['input']))]
                done = execution.run(command, prefix, timeout=125)
                require(done.returncode == 0 and not Path(str(prefix)+'.stderr').read_bytes(), 'LSP_SESSION_EXIT')
                initialized = check_response(session, Path(str(prefix)+'.stdout').read_bytes(), version)
                if side == 'managed':
                    initializations[session['id']] = initialized
                else:
                    require(exact_json(initializations[session['id']], initialized), 'LSP_INITIALIZE_PARITY')
                result['rows'].append({'side': side, 'sessionId': session['id'], 'status': 'passed',
                    'cases': [c['id'] for c in session['cases']], 'processIndex': len(result['processes'])-1})
                result['completed'] += 1
                result['diagnosticCompleted'] += len(session['cases'])
                execution.save()
                print(side, session['id'], len(session['cases']), 'PASS', flush=True)
        result['status'] = 'passed'
    except BaseException as caught:
        error = caught
    finally:
        result['finishedAtUtc'] = datetime.now(timezone.utc).isoformat()
        execution.finalize(error, cleanup=False)
    if error is not None:
        raise error
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    value = execute(ROOT, args.contract, args.output)
    print(json.dumps({k: value[k] for k in ('status', 'completed', 'total', 'diagnosticCompleted',
                                          'diagnosticTotal', 'inputsStable', 'processesStopped')}))
