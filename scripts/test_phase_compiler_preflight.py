"""Failure cases for admitting a superseded compiler preflight with a closed build."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from completed_artifact_plan import read_record
from phase_compiler_preflight import CompilerPreflight, projection_build_inputs
from phase_auxiliary_observations import _retired_llvm_inputs
from phase_replay_coverage import ReplayCoverage
from source_phase_context import authority
from verification_observations import InputSnapshot, PRODUCER_TOOLS


class CompilerPreflightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent.parent / 'artifacts/scratch')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        reader = self.reader = ReplayCoverage.__new__(ReplayCoverage)
        reader.root = self.root
        reader.hashes = InputSnapshot()
        self.name = authority.COMPILER_PREFLIGHT
        self.native = self.file('compiler.exe', 'verified native')
        self.current = self.file(self.name, 'new checks')
        self.archive = self.file('artifacts/verification/snapshots/build/' + Path(self.name).name, 'prior checks')
        self.prior = self.file('receipts/prior.ps1', 'prior checks')
        self.fixture = self.file('fixture.ps1', 'actual fixture')
        tools = {name: [] for name in PRODUCER_TOOLS}
        tools[self.name] = [self.archive]
        self.save('artifacts/verification/snapshots/producer-origins.json', dict(schemaVersion=1, tools=tools))
        sources = [self.file('tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt', 'driver.slg'),
                   self.file('driver.slg', 'compiler source'), self.file('stdlib/base.slg', 'library source')]
        self.before = dict(path=self.name, sha256=self.prior['sha256'])
        pins = {str(self.root / x['path']): x['sha256'] for x in [*sources, self.before]}
        fingerprint = self.fingerprint(pins)
        self.birth = dict(status='passed', exit=0, completed=1, total=1, inputsStable=True, processesStopped=True,
                          compilerSha256=self.native['sha256'], optimization='O2', jobs=24,
                          generatedOutputHashes={str(self.root / 'compiler.exe'): self.native['sha256']},
                          inputHashes=pins, inputHashesStart=pins, inputHashesEnd=pins,
                          inputFingerprint=fingerprint, finalInputFingerprint=fingerprint,
                          inputFingerprintKind='sha256-canonical-input-json-v1',
                          processes=[dict(exit=0, shutdownConfirmed=True, command=['build-focused-selfhost-compiler.ps1'],
                                          naturalShutdownObservation={'outcome': 'drained'})])
        self.seal(self.birth)

    def fingerprint(self, pins):
        data = dict(inputs=pins, optimization='O2', jobs=24, target='windows-x64')
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest().upper()

    def seal(self, birth):
        reader = self.reader
        self.build = self.save('birth.json', birth)
        self.origin = dict(native=self.build, before=self.before, archive=self.prior)
        self.run = dict(command=['pwsh', '-NoProfile', '-File', self.name, '-StaticAssertionsOnly',
                                 '-CollectStaticAssertionFailures'], exitCode=0, inputsStable=True,
                        files=[self.current, self.fixture],
                        log=self.file('check.log', '[selfhost compiler static assertions] PASS checks'))
        self.guard = dict(status='passed', input=self.save('input.json', self.origin), previous=self.prior,
                          current=self.current, fixture=self.fixture, checks=[self.save('run.json', self.run)])
        self.unit = dict(status='passed', completed=1, total=1, passed=1, build=self.build, native=self.native,
                         buildProducer=self.origin, guard=self.guard, preflightRevision=self.save('guard.json', self.guard))
        self.ref = self.save('unit.json', self.unit)
        reader.manifest = dict(compilerPreflight=self.ref, compilerBinaries={'selfhost': self.native},
                               buildViews={'selfhost': self.save('view.json', dict(actualBuildRecord=self.build))})
        self.admission = self.save('admission.json', dict(fixtureInputHashes={}))
        self.plan = dict(fixtureAdmission=self.admission['path'], inputHashes={})
        reader.contract = dict(windows=self.save('sweep.json', dict(build=self.build, plan=self.save('plan.json', self.plan))))

    def file(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
        return dict(path=name, sha256=hashlib.sha256(path.read_bytes()).hexdigest().upper())

    def save(self, name, data):
        return self.file(name, json.dumps(data))

    def binding(self):
        return CompilerPreflight(self.reader, self.ref, self.build, self.native)

    def test_original_and_current_are_both_rechecked(self):
        before = deepcopy(self.birth)
        inputs = projection_build_inputs(self.reader, self.root, self.birth)
        self.assertEqual(before, self.birth)
        self.assertIn(self.root / self.archive['path'], inputs)
        view = self.binding().sweep_reader(self.reader)
        self.assertEqual(view.reference(self.name)['sha256'], self.prior['sha256'])
        self.assertEqual(self.reader.reference(self.name), self.current)
        self.reader.hashes.finish()
        self.file(self.name, 'changed after review')
        with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED_BEFORE_ACCEPTANCE'):
            self.reader.hashes.finish()

    @patch('phase_requalified_coverage.read')
    def test_fingerprint_covers_the_recorded_names(self, read):
        read.side_effect = lambda path: read_record(path, self.root)

        def former(value):
            return json.loads(json.dumps(value).replace(json.dumps(str(self.root))[1:-1], 'P:\\\\MyWorks\\\\Sollang'))

        birth = former(self.birth)
        digest = self.fingerprint(birth['inputHashes'])
        self.assertNotEqual(digest, self.birth['inputFingerprint'])
        self.seal(dict(birth, inputFingerprint=digest, finalInputFingerprint=digest))
        self.assertEqual(self.binding().build['inputHashes'], self.birth['inputHashes'])
        self.reader.hashes = InputSnapshot()
        self.seal(birth)
        with self.assertRaisesRegex(ValueError, 'PREFLIGHT_FINGERPRINT'):
            self.binding()

    def test_no_reference_keeps_strict_build_pins(self):
        del self.reader.manifest['compilerPreflight']
        with self.assertRaisesRegex(ValueError, 'SOURCE_INPUT_DRIFT'):
            projection_build_inputs(self.reader, self.root, self.birth)

    def test_retired_llvm_carries_only_the_build_guard(self):
        pins = {str(self.root / r['path']): r['sha256'] for r in (self.native, self.build, self.before)}
        observed = _retired_llvm_inputs(self.reader, self.root, dict(inputHashes=pins))
        self.assertEqual(observed, {str(self.root / self.name): {
            'path': str(self.root / self.archive['path']), 'sha256': self.prior['sha256']}})
        for name in pins:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'LLVM_(BUILD_BINDING|PREFLIGHT_PIN)'):
                _retired_llvm_inputs(self.reader, self.root, dict(inputHashes={**pins, name: '0'*64}))
        self.reader.hashes.finish()

    def test_archive_bytes_are_required(self):
        (self.root / self.archive['path']).write_bytes(b'other guard')
        with self.assertRaisesRegex(authority.PhaseClosureError, 'original producer bytes changed'):
            self.binding()

    def test_build_and_product_must_match(self):
        with self.assertRaisesRegex(ValueError, 'PREFLIGHT_PRODUCT'):
            CompilerPreflight(self.reader, self.ref, self.build, self.fixture)
        with self.assertRaisesRegex(ValueError, 'PREFLIGHT_BUILD'):
            self.binding().build_inputs(self.root, dict(self.birth, inputHashesEnd={}))

    def test_source_drift_is_never_projected(self):
        for source in ['driver.slg', 'stdlib/base.slg']:
            with self.subTest(source=source):
                path = self.root / source
                previous = path.read_bytes()
                path.write_bytes(b'changed')
                try:
                    with self.assertRaisesRegex(ValueError, 'SOURCE_INPUT_DRIFT'):
                        self.binding().build_inputs(self.root, self.birth)
                finally:
                    path.write_bytes(previous)

    def test_current_recheck_must_pass(self):
        self.run['exitCode'] = 1
        self.guard['checks'] = [self.save('failed.json', self.run)]
        self.unit['preflightRevision'] = self.save('failed-guard.json', self.guard)
        self.ref = self.save('failed-unit.json', self.unit)
        with self.assertRaisesRegex(ValueError, 'PREFLIGHT_RECHECK'):
            self.binding()

    def test_preflight_cannot_be_a_fixture(self):
        self.plan['fixtureAdmission'] = self.save('bad-admission.json', dict(
            fixtureInputHashes={str(self.root / self.name): self.prior['sha256']}))['path']
        self.reader.contract['windows'] = self.save('bad-sweep.json', dict(
            build=self.build, plan=self.save('bad-plan.json', self.plan)))
        with self.assertRaisesRegex(ValueError, 'PREFLIGHT_SWEEP_INPUT'):
            self.binding().sweep_reader(self.reader)
