import json
from pathlib import Path
import tempfile
import unittest

from source_phase_context import authority


class SealedReadOnlyConsumerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.name = 'scripts/verification_phase_intake.py'
        path = self.root/self.name
        path.parent.mkdir()
        path.write_bytes(b'current reader')
        self.snapshot = self.root/'artifacts/verification/snapshots/old/consumer/verification_phase_intake.py'
        self.snapshot.parent.mkdir(parents=True)
        self.snapshot.write_bytes(b'original read-only reader')
        self.expected = authority.file_hash(self.snapshot)
        self.registry = {'schemaVersion': 1, 'tools': {**dict.fromkeys(authority.READONLY_CONSUMERS, []),
            self.name: [{'path': self.snapshot.relative_to(self.root).as_posix(), 'sha256': self.expected}]}}

    def save(self):
        (self.root/'artifacts/verification/snapshots/readonly-consumer-origins.json').write_text(
            json.dumps(self.registry), encoding='utf-8')

    def test_exact_original_read_only_consumer_is_retained(self):
        self.save()
        self.assertEqual(authority.phase_input_file(self.root, self.name, self.expected), self.snapshot)

    def test_read_only_registry_cannot_expand_to_runtime_sources(self):
        self.registry['tools']['source.slg'] = []
        self.save()
        with self.assertRaisesRegex(ValueError, 'consumer origin scope differs'):
            authority.phase_input_file(self.root, self.name, self.expected)

    def test_unknown_or_duplicate_reader_origin_is_rejected(self):
        self.save()
        with self.assertRaisesRegex(ValueError, 'identity missing'):
            authority.phase_input_file(self.root, self.name, 'A'*64)
        self.registry['tools'][self.name].append(self.registry['tools'][self.name][0])
        self.save()
        with self.assertRaisesRegex(ValueError, 'identity missing or ambiguous'):
            authority.phase_input_file(self.root, self.name, self.expected)

    def test_changed_reader_bytes_are_rejected(self):
        self.save()
        self.snapshot.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'consumer bytes changed'):
            authority.phase_input_file(self.root, self.name, self.expected)

    def test_read_only_registry_cannot_authorize_an_unrelated_tool(self):
        self.save()
        other = self.root/'scripts/other.py'
        other.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'case execution input changed'):
            authority.phase_input_file(self.root, other.relative_to(self.root), self.expected)


if __name__ == '__main__':
    unittest.main()
