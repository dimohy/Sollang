"""Simple SDK records keep original commands, oracles and closed raw streams."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from verification_sdk_observations import sdk_observations


class SdkObservations(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.base = self.root / 'artifacts/verification/runs/sdk'
        self.compiler = self.root / 'compiler.dll'
        self.source = self.root / 'examples/regression/simple.slg'
        self.expected = self.root / 'examples/regression/expected/simple.stdout.txt'
        self.product = self.base / 'compiler-artifacts/program.exe'
        for p, data in ((self.compiler, b'compiler'), (self.source, b'main {}'),
                        (self.expected, b'ok\n'), (self.product, b'program')):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        self.child = self.base / 'cases/simple/result.json'
        self.record = self.base / 'result.json'
        self.plan = self.base / 'cleanup.json'
        self.execution = Path(str(self.plan) + '.execution.json')
        self.manifest = self.root / 'manifest.json'
        self.processes = []
        commands = [(['dotnet', str(self.compiler), 'build', str(self.source), '-o', str(self.product),
                      '--target', 'windows-x64', '--llvm', str(self.root / '.tools/llvm-22.1.8'), '-O1'], 'compile'),
                    ([str(self.product)], 'run')]
        for i, (command, role) in enumerate(commands):
            stdout, stderr = self.child.parent / f'{i}.stdout', self.child.parent / f'{i}.stderr'
            stdout.parent.mkdir(parents=True, exist_ok=True)
            stdout.write_bytes(b'ok\n' if role == 'run' else b'build succeeded\n')
            stderr.write_bytes(b'')
            self.processes.append(dict(index=i, pid=i+100, command=command, role=role, case='simple',
                workingDirectory=str(self.root), input=None, environment=None, exit=0, actualExit=0,
                error=None, shutdownConfirmed=True, startedAtUtc='2026-11-14T00:00:00+00:00',
                finishedAtUtc='2026-11-14T00:00:01+00:00',
                commandInputHashes={str(p): self.digest(p) for p in
                    ((self.compiler, self.source) if role == 'compile' else (self.product,))},
                stdoutPath=str(stdout), stderrPath=str(stderr), stdoutSha256=self.digest(stdout),
                stderrSha256=self.digest(stderr)))
        oracle = dict(kind='runtime', expectedPath=str(self.expected), requiredLlvmAssertions=False)
        self.child_value = dict(id='simple', status='passed', oracle=oracle,
                                requiresSelfHostCompiler=False, processes=self.processes)
        self.record_value = dict(status='passed', verificationScope='regression', target='windows-x64',
            completed=1, total=1, selectedCatalog=['simple'], inputsStable=True, processesStopped=True,
            compiler=str(self.compiler), compilerSha256=self.digest(self.compiler),
            fixtureInputHashes={str(p): self.digest(p) for p in (self.source, self.expected)},
            inputHashes={str(p): self.digest(p) for p in (self.compiler, self.source, self.expected)},
            processes=self.processes, cases=[])
        self.refresh()

    @staticmethod
    def digest(p):
        return hashlib.sha256(p.read_bytes()).hexdigest().upper()

    def write(self, p, v):
        p.write_text(json.dumps(v), encoding='utf-8')

    def ref(self, p):
        return dict(path=str(p), sha256=self.digest(p))

    def refresh(self):
        self.write(self.child, self.child_value)
        row = {k: v for k, v in self.child_value.items() if k != 'processes'}
        row.update(resultPath=str(self.child), resultSha256=self.digest(self.child), processes=[0, 1])
        self.record_value['cases'] = [row]
        self.write(self.record, self.record_value)
        owner = dict(path=str(self.record), sha256=self.digest(self.record), output=str(self.base), disposition='verified-complete')
        self.write(self.plan, dict(repoRoot=str(self.root), files=0, directories=0, logicalBytes=0,
                                   targets=[], completionRecords=[owner]))
        self.write(self.execution, dict(schemaVersion=1, status='completed', plannedFiles=0,
            plannedDirectories=0, logicalBytes=0, completionDispositions=[dict(output=str(self.base),
            disposition='verified-complete', recordStatus='passed')]))
        self.write(self.manifest, dict(schemaVersion=1, record=self.ref(self.record), cases=['simple'],
            compiler=self.ref(self.compiler), cleanup=dict(plan=self.ref(self.plan), execution=self.ref(self.execution))))

    def verify(self):
        # Plan shape/permissions are the lifecycle module's separately tested contract.
        with patch('completed_artifact_plan.validate_plan'):
            return sdk_observations(self.manifest, root=self.root)

    def test_complete_original(self):
        self.assertEqual(self.verify()['completed'], 1)

    def test_live_products_do_not_require_cleanup(self):
        value = json.loads(self.manifest.read_bytes())
        del value['cleanup']
        self.write(self.manifest, value)
        self.assertEqual(self.verify()['completed'], 1)

    def test_missing_product_requires_cleanup(self):
        value = json.loads(self.manifest.read_bytes())
        del value['cleanup']
        self.write(self.manifest, value)
        self.product.unlink()
        with self.assertRaisesRegex(ValueError, 'SDK_MISSING_CLEANUP'):
            self.verify()

    def test_source_changed(self):
        self.source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'SDK_INPUT_CHANGED'):
            self.verify()

    def test_raw_output_changed(self):
        Path(self.processes[1]['stdoutPath']).write_bytes(b'wrong\n')
        with self.assertRaisesRegex(ValueError, 'SDK_RAW_STREAM_CHANGED'):
            self.verify()

    def test_rehashed_wrong_runtime_still_rejected(self):
        p = Path(self.processes[1]['stdoutPath']); p.write_bytes(b'wrong\n')
        self.processes[1]['stdoutSha256'] = self.digest(p)
        self.refresh()
        with self.assertRaisesRegex(ValueError, 'SDK_RUNTIME_DIFFERS'):
            self.verify()

    def test_wrong_profile(self):
        self.processes[0]['command'][-1] = '-O0'
        self.refresh()
        with self.assertRaisesRegex(ValueError, 'SDK_BUILD_PROFILE_CHANGED'):
            self.verify()

    def test_unclosed(self):
        self.processes[0]['shutdownConfirmed'] = False
        self.refresh()
        with self.assertRaisesRegex(ValueError, 'SDK_PROCESS_NOT_CLOSED'):
            self.verify()

    def test_unproved_missing_program(self):
        self.product.unlink()
        with self.assertRaisesRegex(ValueError, 'SDK_RETIRED_BINARY_CHANGED'):
            self.verify()

    def test_extra_parent_process(self):
        self.record_value['processes'] = self.processes + [copy.deepcopy(self.processes[0])]
        self.refresh()
        with self.assertRaisesRegex(ValueError, 'SDK_UNASSIGNED_PROCESS'):
            self.verify()

    def test_changed_child(self):
        self.child.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'SDK_REFERENCE_CHANGED'):
            self.verify()

    def test_unsupported_arguments_cannot_vanish(self):
        (self.expected.parent / 'simple.args.txt').write_text('--extra')
        with self.assertRaisesRegex(ValueError, 'SDK_UNSUPPORTED_CASE_CONTRACT'):
            self.verify()


if __name__ == '__main__':
    unittest.main()
