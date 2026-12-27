"""Authenticate the exact static compiler check used by a closed native build.

A compiler source, fixture, command, executable or expected result cannot be
redirected. Keep the current check, its revalidation and the original bytes
under the same input snapshot for the entire review.
"""
import hashlib
import json
from pathlib import Path
from copy import copy

from source_phase_context import authority
from verification_observations import InputSnapshot, require
from verification_source_proof import current_build_inputs


def _closed_build(root, build, recorded, binary, before):
    pins = build.get('inputHashes')
    require(build.get('status') == 'passed' and build.get('inputsStable') is True
            and build.get('processesStopped') is True and type(build.get('exit')) is int and build['exit'] == 0
            and build.get('completed') == build.get('total') == 1
            and build.get('compilerSha256') == binary['sha256']
            == build['generatedOutputHashes'].get(str(root / binary['path']))
            and isinstance(pins, dict) and pins == build.get('inputHashesStart') == build.get('inputHashesEnd')
            and pins.get(str(root / authority.COMPILER_PREFLIGHT)) == before['sha256'],
            'COMPILER_PREFLIGHT_BUILD')
    # The fingerprint covers the names as they were recorded, not the places the files have now.
    data = dict(inputs=recorded['inputHashes'], optimization=build['optimization'], jobs=build['jobs'], target='windows-x64')
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest().upper()
    require(build.get('inputFingerprintKind') == 'sha256-canonical-input-json-v1'
            and build.get('inputFingerprint') == build.get('finalInputFingerprint') == fingerprint,
            'COMPILER_PREFLIGHT_FINGERPRINT')
    processes = build.get('processes')
    require(isinstance(processes, list) and len(processes) == 1
            and processes[0].get('exit') == 0 and processes[0].get('shutdownConfirmed') is True
            and processes[0].get('naturalShutdownObservation', {}).get('outcome') == 'drained'
            and 'build-focused-selfhost-compiler.ps1' in processes[0]['command'][-1]
            and Path(authority.COMPILER_PREFLIGHT).name not in ' '.join(processes[0]['command']),
            'COMPILER_PREFLIGHT_COMMAND')


class CompilerPreflight:
    """One binding from the recorded compiler guard to its sealed original."""

    def __init__(self, reader, ref, build_ref, binary):
        name = authority.COMPILER_PREFLIGHT
        unit = reader.linked(ref)
        require(unit['status'] == 'passed' and unit['completed'] == unit['passed'] == unit['total'] > 0
                and unit['build'] == unit['buildProducer']['native'] == build_ref
                and unit['native'] == binary == reader.reference(binary['path']),
                'COMPILER_PREFLIGHT_PRODUCT')
        guard = reader.linked(unit['preflightRevision'])
        origin = unit['buildProducer']
        require(guard == unit['guard'] and guard['status'] == 'passed'
                and reader.linked(guard['input']) == origin
                and guard['current'] == reader.reference(name)
                and origin['before']['path'] == name
                and guard['previous'] == origin['archive'] == reader.reference(guard['previous']['path'])
                and guard['previous']['sha256'] == origin['before']['sha256'] != guard['current']['sha256'],
                'COMPILER_PREFLIGHT_REVISION')
        run = reader.linked(guard['checks'][-1])
        require(run['command'] == ['pwsh', '-NoProfile', '-File', name, '-StaticAssertionsOnly',
                                   '-CollectStaticAssertionFailures']
                and run['inputsStable'] is True and type(run['exitCode']) is int and run['exitCode'] == 0
                and guard['current'] in run['files'] and guard['fixture'] in run['files']
                and all(reader.reference(r['path']) == r for r in [*run['files'], run['log']])
                and b'[selfhost compiler static assertions] PASS ' in reader.local(run['log']['path']).read_bytes(),
                'COMPILER_PREFLIGHT_RECHECK')
        self.build = reader.linked(build_ref)
        recorded = json.loads(reader.local(build_ref['path']).read_bytes())
        _closed_build(reader.root, self.build, recorded, binary, origin['before'])
        self.current = reader.local(name)
        self.previous = guard['previous']['sha256']
        self.live = reader.hashes
        self.live.hash(reader.local('artifacts/verification/snapshots/producer-origins.json'))
        self.original = authority.phase_input_file(reader.root, name, self.previous)
        require(self.live.hash(self.original) == self.previous and self.current != self.original,
                'COMPILER_PREFLIGHT_ARCHIVE')

    def build_inputs(self, root, birth):
        # Hand the source verifier the original file for the one non-source
        # input. All digests, source names and the on-disk receipt stay intact.
        require(birth == self.build, 'COMPILER_PREFLIGHT_BUILD')
        pins = dict(birth['inputHashes'])
        require(str(self.original) not in pins, 'COMPILER_PREFLIGHT_DUPLICATE')
        pins[str(self.original)] = pins.pop(str(self.current))
        view = dict(birth, inputHashes=pins, inputHashesStart=pins, inputHashesEnd=pins)
        return current_build_inputs(root, view)

    def sweep_reader(self, reader):
        """Resolve closed batch pins only while verifying the original sweep."""
        sweep = reader.linked(reader.contract['windows'])
        require(reader.linked(sweep['build']) == self.build, 'COMPILER_PREFLIGHT_SWEEP_BUILD')
        plan = reader.linked(sweep['plan'])
        admission = reader.local(plan['fixtureAdmission'])
        self.live.hash(admission)
        frozen = json.loads(admission.read_bytes())['fixtureInputHashes']
        require(str(self.current) not in plan['inputHashes'] and str(self.current) not in frozen,
                'COMPILER_PREFLIGHT_SWEEP_INPUT')
        view = copy(reader)
        view.hashes = _SweepPins(self)
        return view

    def resolve(self, name, expected):
        path = Path(name)
        if path == self.current:
            require(expected == self.previous, 'COMPILER_PREFLIGHT_UNEXPECTED_PIN')
            return self.original
        return path


def projection_preflight(review, root):
    require(root == review.root, 'COMPILER_PREFLIGHT_ROOT')
    build = review.linked(review.manifest['buildViews']['selfhost'])['actualBuildRecord']
    return CompilerPreflight(review, review.manifest['compilerPreflight'], build,
                             review.manifest['compilerBinaries']['selfhost'])


def projection_build_inputs(review, root, birth):
    if 'compilerPreflight' not in review.manifest:
        return current_build_inputs(root, birth)
    return projection_preflight(review, root).build_inputs(root, birth)


class _SweepPins(InputSnapshot):
    """The sweep reader compares every returned digest to its recorded pin."""

    def __init__(self, verified):
        self.verified = verified

    def hash(self, path):
        selected = self.verified.resolve(path, self.verified.previous)
        return self.verified.live.hash(selected)

    def finish(self):
        self.verified.live.finish()
