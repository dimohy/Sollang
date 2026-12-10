import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from verification_library_reuse import admit, sha

class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.compiler = self.root/'compiler.exe'; self.compiler.write_bytes(b'compiler')
        self.source = self.root/'case.slg'; self.source.write_bytes(b'source')
        self.stdout = self.root/'build.stdout'; self.stdout.write_bytes(b'')
        self.stderr = self.root/'build.stderr'; self.stderr.write_bytes(b'expected error\n')
        self.contract = dict(cases=[dict(id='reject',source='case.slg',stderr='expected error\n')],
                             positive={},target='windows-x64',optimization='O0',jobs=1,wholeCaseSeconds=180)
        self.origin = self.root/'contract.json'; self.origin.write_text(json.dumps(self.contract))
        command=[str(self.compiler),'build',str(self.source),'-o',str(self.root/'math.dll'),
                 '--library','--target','windows-x64','--llvm',str(self.root/'.tools/llvm-22.1.8'),
                 '--jobs','1','-O0']
        self.record=dict(status='passed',completed=8,total=8,inputsStable=True,processesStopped=True,
            inputHashes={str(p):sha(p) for p in (self.compiler,self.source,self.origin)},
            cases=[dict(id='reject',passed=True,exit=1,stderr='expected error\n')],
            processes=[dict(command=command,exit=1,shutdownConfirmed=True,durationMilliseconds=10,
                stdoutPath=str(self.stdout),stdoutSha256=sha(self.stdout),
                stderrPath=str(self.stderr),stderrSha256=sha(self.stderr))])
        self.path=self.root/'result.json'
    def tearDown(self):
        self.temp.cleanup()
    def check(self,contract=None):
        self.path.write_text(json.dumps(self.record))
        return admit(self.path,self.contract if contract is None else contract,self.compiler,self.root,False)
    def test_identical_rejection(self):
        rows,_=self.check();self.assertTrue(rows['reject']['reused'])
    def test_input_drift(self):
        self.source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'INPUT_DRIFT'):self.check()
    def test_command_profile(self):
        self.record['processes'][0]['command'][-1]='-O1'
        with self.assertRaisesRegex(ValueError,'COMMAND'):self.check()
    def test_oracle_change(self):
        contract=copy.deepcopy(self.contract);contract['cases'][0]['stderr']='other'
        with self.assertRaisesRegex(ValueError,'CONTRACT'):self.check(contract)
    def test_observed_failure(self):
        self.record['processes'][0]['exit']=2
        with self.assertRaisesRegex(ValueError,'PROCESS_EXIT'):self.check()
    def test_live_process(self):
        self.record['processes'][0]['shutdownConfirmed']=False
        with self.assertRaisesRegex(ValueError,'PROCESS_EXIT'):self.check()
    def test_log_drift(self):
        self.stderr.write_bytes(b'other')
        with self.assertRaisesRegex(ValueError,'STREAM_HASH'):self.check()
    def test_incomplete_result(self):
        self.record['completed']=7
        with self.assertRaisesRegex(ValueError,'NOT_CLOSED'):self.check()

class LibraryObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import verification_focused_proof as consumer
        cls.consumer = consumer
        cls.root = Path(__file__).resolve().parent.parent
        cls.qualification = cls.root / 'scripts/contracts/evidence/source13293/library-abi-current/qualification.json'

    def test_actual_dll_calls_and_rejection_reuse_without_reexecution(self):
        import subprocess
        original_popen = subprocess.Popen
        def readonly_scan(command, *args, **kwargs):
            self.assertEqual(command[:3], ['pwsh', '-NoProfile', '-Command'])
            self.assertIn('Get-CimInstance Win32_Process', command[3])
            return original_popen(command, *args, **kwargs)
        with patch('subprocess.Popen', side_effect=readonly_scan):
            result = self.consumer.library_observations(self.qualification)
        self.assertEqual(result['completedRecords'], 4)
        self.assertEqual(result['originalDllCalls'], 14)
        self.assertEqual(result['reusedRejections'], 14)
        self.assertEqual(result['newDllExecutions'], 0)

    def test_changed_qualification_reference_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=self.root / 'artifacts/scratch') as folder:
            value = json.loads(self.qualification.read_bytes())
            value['groups'][0]['result']['sha256'] = '0' * 64
            path = Path(folder) / 'qualification.json'
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, 'LIBRARY_REFERENCE_CHANGED'):
                self.consumer.library_observations(path)

    def test_changed_actual_call_arguments_are_rejected(self):
        original = self.consumer.closed_processes
        def changed(proof, path, hashes):
            result = original(proof, path, hashes)
            if str(path).replace('\\', '/').endswith('/library-abi/managed/0/result.json'):
                result = copy.deepcopy(result)
                next(p for p in result.values() if Path(p['stdoutPath']).name == 'call.stdout')['command'][-2] = '[]'
            return result
        with patch.object(self.consumer, 'closed_processes', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_CALL_CHANGED'):
                self.consumer.library_observations(self.qualification)

    def test_changed_recorded_interface_is_rejected(self):
        original = self.consumer.read
        def changed(path):
            result = original(path)
            if str(path).replace('\\', '/').endswith('/library-abi/managed/0/result.json'):
                result['interface']['exports'][0]['name'] = 'changed'
            return result
        with patch.object(self.consumer, 'read', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_INTERFACE_CHANGED'):
                self.consumer.library_observations(self.qualification)

    def test_reused_rejection_requires_original_process_link(self):
        original = self.consumer.read
        def changed(path):
            result = original(path)
            if str(path).replace('\\', '/').endswith('/library-abi/managed/1/result.json'):
                result['cases'][0]['reusedResultSha256'] = '0' * 64
            return result
        with patch.object(self.consumer, 'read', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'LIBRARY_REUSE_CHANGED'):
                self.consumer.library_observations(self.qualification)


if __name__=='__main__':unittest.main()
