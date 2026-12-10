"""Original-session validation rejects framing and diagnostic substitutions."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from verification_lsp_observations import closed, _InventorySnapshotReview

from verification_lsp_sessions import SessionReview, WRAPPER, check_response, exact_json, execute, frames


class InventorySnapshotControls(unittest.TestCase):
    def fixture(self, root, *, changed_type=False, inventory_name='scripts/contracts/structural-parity-detail.json'):
        import hashlib
        inventory = root/inventory_name
        inventory.parent.mkdir(parents=True, exist_ok=True)
        original = {'phaseProgress': [
            {'phase': 'type-commit', 'decisionInventory': {'requiredDecisionIds': ['type-a'], 'decisions': ['unchanged']}},
            {'phase': 'semantic-analysis', 'status': 'partial'}]}
        snapshot = root/'artifacts/verification/reference/inventory.json'
        snapshot.parent.mkdir(parents=True)
        snapshot.write_text(json.dumps(original), encoding='utf-8')
        digest = hashlib.sha256(snapshot.read_bytes()).hexdigest().upper()
        current = copy.deepcopy(original)
        current['phaseProgress'][1]['status'] = 'complete'
        if changed_type:
            current['phaseProgress'][0]['decisionInventory']['decisions'] = ['changed']
        inventory.write_text(json.dumps(current), encoding='utf-8')
        contract = root/'contract.json'
        contract.write_text(json.dumps({'schemaVersion': 1, 'mode': 'original-lsp-sessions',
            'originalProcessWrapper': WRAPPER, 'originalSessionTimeoutSeconds': 120,
            'compilers': {'managed': {'path': 'compiler.exe'}, 'native': {'path': 'native.exe'}},
            'sourceInventory': {'path': inventory_name, 'sha256': digest}}), encoding='utf-8')
        return contract, inventory, snapshot, digest

    def test_explicit_snapshot_keeps_exact_original_and_current_type_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, inventory, snapshot, digest = self.fixture(root)
            review = _InventorySnapshotReview(root, contract, snapshot)
            self.assertEqual(review.linked(review.contract['sourceInventory']), snapshot)
            self.assertEqual(review.inventory_input(str(inventory), digest), snapshot)
            self.assertTrue(review.inventory_reuse['currentTypeInventoryUnchanged'])
            self.assertEqual(review.inventory_reuse['newRuntimeExecutions'], 0)
            review.hashes.finish()

    def test_default_has_no_snapshot_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, _, _, _ = self.fixture(root)
            review = SessionReview(root, contract)
            with self.assertRaisesRegex(ValueError, 'LSP_REFERENCE_CHANGED'):
                review.linked(review.contract['sourceInventory'])

    def test_changed_type_inventory_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, _, snapshot, _ = self.fixture(root, changed_type=True)
            with self.assertRaisesRegex(ValueError, 'LSP_INVENTORY_TYPE_CHANGED'):
                _InventorySnapshotReview(root, contract, snapshot)

    def test_changed_snapshot_bytes_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, _, snapshot, _ = self.fixture(root)
            snapshot.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'LSP_INVENTORY_SNAPSHOT_CHANGED'):
                _InventorySnapshotReview(root, contract, snapshot)

    def test_snapshot_outside_verification_area_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, _, snapshot, _ = self.fixture(root)
            outside = root/'outside.json'
            outside.write_bytes(snapshot.read_bytes())
            with self.assertRaisesRegex(ValueError, 'LSP_INVENTORY_SNAPSHOT_BOUNDARY'):
                _InventorySnapshotReview(root, contract, outside)

    def test_other_inventory_path_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, _, snapshot, _ = self.fixture(root, inventory_name='other.json')
            with self.assertRaisesRegex(ValueError, 'LSP_INVENTORY_REUSE_SCOPE'):
                _InventorySnapshotReview(root, contract, snapshot)

    def test_other_input_and_changed_record_pin_do_not_relocate(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, inventory, snapshot, digest = self.fixture(root)
            review = _InventorySnapshotReview(root, contract, snapshot)
            self.assertIsNone(review.inventory_input('program.slg', digest))
            with self.assertRaisesRegex(ValueError, 'LSP_INVENTORY_INPUT_CHANGED'):
                review.inventory_input(str(inventory), '0'*64)

    def test_current_inventory_drift_after_review_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            contract, inventory, snapshot, _ = self.fixture(root)
            review = _InventorySnapshotReview(root, contract, snapshot)
            inventory.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'INPUT_CHANGED'):
                review.hashes.finish()


def wire(values):
    output = b''
    for value in values:
        data = json.dumps(value, ensure_ascii=False).encode('utf-8')
        output += b'Content-Length: '+str(len(data)).encode()+b'\r\n\r\n'+data
    return output


class CompilerReferenceControls(unittest.TestCase):
    def contract(self, root, managed='compiler.exe', native='native.exe'):
        path = root / 'contract.json'
        path.write_text(json.dumps({
            'schemaVersion': 1, 'mode': 'original-lsp-sessions',
            'originalProcessWrapper': WRAPPER, 'originalSessionTimeoutSeconds': 120,
            'compilers': {'managed': {'path': managed}, 'native': {'path': native}},
        }), encoding='utf-8')
        return path

    def test_managed_dll_is_rejected_before_output_or_process_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for side in ('managed', 'native'):
                with self.subTest(side=side):
                    refs = {'managed': 'compiler.exe', 'native': 'native.exe'}
                    refs[side] = 'compiler.DLL'
                    path = self.contract(root, **refs)
                    with patch('verification_lsp_sessions.VerificationExecution') as runner:
                        with self.assertRaisesRegex(ValueError, 'LSP_DIRECT_COMPILER_EXECUTABLE'):
                            execute(root, path, root / 'output')
                        runner.assert_not_called()
                    self.assertFalse((root / 'output').exists())

    def test_original_apphost_references_are_accepted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            SessionReview(root, self.contract(root))

    def test_extensionless_executable_reference_remains_supported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            SessionReview(root, self.contract(root, native='native-compiler'))


class SessionControls(unittest.TestCase):
    def setUp(self):
        self.session = {'initializeId': 1, 'shutdownId': 99, 'cases': [
            {'id': 'a', 'uri': 'file:///한글.slg', 'expectedDiagnostics': []},
            {'id': 'b', 'uri': 'file:///b.slg', 'expectedDiagnostics': [
                {'severity': 1, 'message': 'exact', 'range': {'start': {'line': 0, 'character': 1},
                                                         'end': {'line': 0, 'character': 2}}}]}]}
        self.replies = [{'jsonrpc': '2.0', 'id': 1, 'result': {
            'capabilities': {}, 'serverInfo': {'version': '0.5.0'}}},
            *[{'jsonrpc': '2.0', 'method': 'textDocument/publishDiagnostics', 'params': {
                'uri': c['uri'], 'diagnostics': copy.deepcopy(c['expectedDiagnostics'])}} for c in self.session['cases']],
            {'jsonrpc': '2.0', 'id': 99, 'result': None}]

    def test_complete_multi_document_session(self):
        self.assertEqual(check_response(self.session, wire(self.replies), '0.5.0'), self.replies[0])

    def test_utf8_lengths_are_byte_lengths(self):
        self.assertEqual(frames(wire(self.replies)), self.replies)

    def test_missing_diagnostic_frame(self):
        with self.assertRaisesRegex(ValueError, 'RESPONSE_COUNT'):
            check_response(self.session, wire(self.replies[:1]+self.replies[2:]), '0.5.0')

    def test_reordered_documents(self):
        self.replies[1], self.replies[2] = self.replies[2], self.replies[1]
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_DIAGNOSTIC'):
            check_response(self.session, wire(self.replies), '0.5.0')

    def test_changed_message(self):
        self.replies[2]['params']['diagnostics'][0]['message'] = 'other'
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_DIAGNOSTIC'):
            check_response(self.session, wire(self.replies), '0.5.0')

    def test_missing_empty_diagnostics_is_not_empty_array(self):
        self.replies[1]['params'].pop('diagnostics')
        with self.assertRaisesRegex(ValueError, 'ORIGINAL_DIAGNOSTIC'):
            check_response(self.session, wire(self.replies), '0.5.0')

    def test_bool_does_not_equal_numeric_severity(self):
        self.assertFalse(exact_json({'severity': True}, {'severity': 1}))

    def test_object_property_order_is_not_an_oracle(self):
        self.assertTrue(exact_json({'a': 1, 'b': 2}, {'b': 2, 'a': 1}))

    def test_bad_shutdown(self):
        self.replies[-1]['result'] = 'not-null'
        with self.assertRaisesRegex(ValueError, 'SHUTDOWN'):
            check_response(self.session, wire(self.replies), '0.5.0')

    def test_wrong_current_version(self):
        with self.assertRaisesRegex(ValueError, 'INITIALIZE_VERSION'):
            check_response(self.session, wire(self.replies), '0.4.0')

    def test_duplicate_length_header(self):
        with self.assertRaisesRegex(ValueError, 'FRAME_LENGTH'):
            frames(b'Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}')

    def test_truncated_body(self):
        with self.assertRaisesRegex(ValueError, 'TRUNCATED'):
            frames(b'Content-Length: 3\r\n\r\n{}')

    def test_duplicate_json_keys(self):
        data = b'{"id":1,"id":2}'
        with self.assertRaisesRegex(ValueError, 'DUPLICATE_JSON_KEY'):
            frames(b'Content-Length: '+str(len(data)).encode()+b'\r\n\r\n'+data)

    def test_non_json_nan(self):
        data = b'{"id":NaN}'
        with self.assertRaisesRegex(ValueError, 'NON_JSON_NUMBER'):
            frames(b'Content-Length: '+str(len(data)).encode()+b'\r\n\r\n'+data)

    def test_failed_process_is_not_admitted(self):
        with self.assertRaisesRegex(ValueError, 'NOT_CLOSED'):
            closed({'exit': 1, 'shutdownConfirmed': True}, 125)

    def test_live_descendant_is_not_admitted(self):
        with self.assertRaisesRegex(ValueError, 'NOT_CLOSED'):
            closed({'exit': 0, 'shutdownConfirmed': True,
                    'naturalShutdownObservation': {'outcome': 'live-descendant'}}, 125)

    def test_late_success_is_not_admitted(self):
        with self.assertRaisesRegex(ValueError, 'BUDGET'):
            closed({'exit': 0, 'shutdownConfirmed': True,
                    'naturalShutdownObservation': {'outcome': 'drained'},
                    'startedAtUtc': '2026-11-14T00:00:00+00:00',
                    'finishedAtUtc': '2026-11-14T00:02:06+00:00'}, 125)


if __name__ == '__main__':
    unittest.main()
