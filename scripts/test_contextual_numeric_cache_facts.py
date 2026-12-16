"""Contract of the bounded semantic facts prefix, independent of later payloads."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "contextual_numeric_cache", Path(__file__).with_name("verify-contextual-numeric-cache.py"))
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def prefix(schema, operations=(("main/call:0:flow:exchange<;>", "ArrayExchange"),
                               ("main/call:1:flow:push<;>", "OwnedArrayPush"))):
    def word(value):
        return struct.pack("<Q", value)

    def text(value):
        encoded = value.encode("utf-8")
        return word(len(encoded)) + encoded

    # The producer writes numeric facts before the optional main scope and the
    # version-dependent function records. The latter are outside this reader.
    header = [6002245291165495635, schema, 101, 202, 303, 0, 0, 0, 0, 0, 1, 0, 0]
    facts = {"provider.value:0": "UInt8", "plain:1": "UInt16", "plus:2": "Int"}
    bindings = {"first": "UInt8", "second": "UInt16"}
    data = struct.pack("<13Q", *header) + bytes(32)
    data += word(len(facts)) + b"".join(text(k) + text(v) for k, v in facts.items())
    if schema == 12:
        data += word(len(operations)) + b"".join(text(k) + text(v) for k, v in operations)
    data += text("consumer.한글")
    data += word(len(bindings)) + b"".join(text(k) + text(v) for k, v in bindings.items())
    return data + hashlib.sha256(data).digest(), (facts, "consumer.한글", bindings)


class ManagedSemanticFacts(unittest.TestCase):
    def read(self, raw):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "facts.semantic"
            path.write_bytes(raw)
            return verifier.semantic_facts(path)

    def test_current_schema12_keeps_exact_types_and_main_identity(self):
        raw, expected = prefix(12)
        self.assertEqual(self.read(raw), expected)

    def test_intrinsic_table_is_explicit_and_checked(self):
        site = "main/call:0:flow:exchange<;>"
        for table in (((site, "unknown"),), ((site, "ArrayExchange"),) * 2):
            with self.subTest(table=table):
                raw, _ = prefix(12, table)
                with self.assertRaisesRegex(ValueError, "INVALID_CONTAINER_INTRINSIC"):
                    self.read(raw)

    def test_previous_prefix_versions_remain_readable(self):
        for version in (9, 10, 11):
            with self.subTest(version=version):
                raw, expected = prefix(version)
                self.assertEqual(self.read(raw), expected)

    def test_unknown_schema_rejected_with_valid_checksum(self):
        raw, _ = prefix(13)
        with self.assertRaisesRegex(ValueError, "CONTEXTUAL_NUMERIC_CACHE_SCHEMA_CHANGED"):
            self.read(raw)

    def test_changed_payload_rejected_before_reading_facts(self):
        raw, _ = prefix(11)
        changed = bytearray(raw)
        changed[140] ^= 1
        with self.assertRaisesRegex(ValueError, "CONTEXTUAL_NUMERIC_CACHE_CHECKSUM_CHANGED"):
            self.read(changed)


class CacheObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import verification_cache_observations as consumer
        cls.consumer = consumer
        cls.root = Path(__file__).resolve().parent.parent
        cls.qualification = cls.root / 'scripts/contracts/evidence/source13293/cache-restoration-current/qualification.json'
        # The five original runs predate later stdlib and producer changes.
        # Use the original input archive contract. Never recompile historical
        # programs or read a different input as evidence of their execution.
        saved = tempfile.TemporaryDirectory(dir=cls.root / 'artifacts' / 'scratch')
        cls.addClassCleanup(saved.cleanup)
        cls.input_archive = cls.original_inputs(Path(saved.name))

    @classmethod
    def original_inputs(cls, directory):
        revision = 'd1ec5149357ca29fb54777bb9e4ebdd02a6681b5'
        groups = cls.consumer.read(cls.qualification)['groups']
        records = [group['result'] for group in groups if group['kind'] != 'api']
        snapshots = [cls.consumer.read(cls.root / row['path'])['inputHashes'] for row in records]
        changed = {}
        for name, digest in snapshots[0].items():
            path = Path(name)
            if not all(snapshot.get(name) == digest for snapshot in snapshots):
                continue
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest().upper() == digest.upper():
                continue
            relative = path.relative_to(cls.root)
            if relative.parts[0] in ('scripts', 'stdlib') and path.suffix in ('.py', '.slg'):
                changed[relative.as_posix()] = digest.upper()
        if not changed:
            return None

        data = subprocess.check_output(['git', 'archive', '--format=tar', revision, '--', *sorted(changed)],
                                       cwd=cls.root)
        inputs = {}
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for name, digest in changed.items():
                raw = archive.extractfile(name).read()
                lf = raw.replace(b'\r\n', b'\n')
                content = next((text for text in (raw, lf, lf.replace(b'\n', b'\r\n'))
                                if hashlib.sha256(text).hexdigest().upper() == digest), None)
                if content is None:
                    raise AssertionError(f'original input differs from execution record: {name}')
                destination = directory / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(content)
                inputs[str(cls.root / name)] = {'path': str(destination), 'sha256': digest}
        manifest = directory / 'inputs.json'
        manifest.write_text(json.dumps({'status': 'original-input-bytes-restored', 'inputs': inputs,
                                        'originalExecutionRecords': [
                                            {**row, 'path': str(cls.root / row['path'])} for row in records]}),
                            encoding='utf8')
        return {'path': str(manifest), 'sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()}

    def observations(self):
        return self.consumer.cache_observations(self.qualification, input_archive=self.input_archive)

    def test_actual_original_cache_records_without_reexecution_or_failed_intermediate_reuse(self):
        import subprocess
        original_popen, original_open = subprocess.Popen, Path.open
        def readonly_scan(command, *args, **kwargs):
            self.assertEqual(command[:3], ['pwsh', '-NoProfile', '-Command'])
            self.assertIn('Get-CimInstance Win32_Process', command[3])
            return original_popen(command, *args, **kwargs)
        def no_failed_intermediate(path, *args, **kwargs):
            self.assertNotEqual(path.name, '.l2.ll.semantic')
            return original_open(path, *args, **kwargs)
        with patch('subprocess.Popen', side_effect=readonly_scan), patch.object(Path, 'open', no_failed_intermediate):
            result = self.observations()
        self.assertEqual(result['completedRecords'], 5)
        self.assertEqual(result['completed'], 9)
        self.assertEqual(result['newCompilerInvocations'], 0)
        self.assertIn('not recorded', result['processEvidence'])

    def changed_record(self, suffix, change):
        original = self.consumer.read
        def changed(path):
            value = original(path)
            if str(path).replace('\\', '/').endswith(suffix):
                change(value)
            return value
        return patch.object(self.consumer, 'read', side_effect=changed)

    def test_changed_provider_order_is_rejected(self):
        def change(value):
            name = next(n for n in value['cases'][0]['sourceHashes'] if n.endswith('provider.slg'))
            value['cases'][0]['sourceHashes'][name] = '0' * 64
        with self.changed_record('/production/managed/result.json', change):
            with self.assertRaisesRegex(ValueError, 'CACHE_SOURCE_ORDER_CHANGED'):
                self.observations()

    def test_changed_captured_numeric_facts_are_rejected(self):
        def change(value):
            facts = value['cases'][1]['numericAnnotations']
            facts[next(iter(facts))] = 'changed'
        with self.changed_record('/production/managed/result.json', change):
            with self.assertRaisesRegex(ValueError, 'CACHE_CAPTURED_FACTS_CHANGED'):
                self.observations()

    def test_missing_unowned_input_cannot_use_cleanup(self):
        def change(value):
            value['inputHashes'][str(self.root / 'scripts/missing-cache-source.slg')] = '0' * 64
        with self.changed_record('/native/link-failure/result.json', change):
            with self.assertRaisesRegex(ValueError, 'CACHE_UNOWNED_INPUT_MISSING'):
                self.observations()

    def test_cache_and_executable_hash_roles_cannot_be_swapped(self):
        def change(value):
            row = value['cases'][0]
            for suffix in ('Before', 'After'):
                row['cacheSha256' + suffix], row['executableSha256' + suffix] = row['executableSha256' + suffix], row['cacheSha256' + suffix]
        with self.changed_record('/native/link-failure/result.json', change):
            with self.assertRaisesRegex(ValueError, 'CACHE_PUBLISHED_IDENTITY_CHANGED'):
                self.observations()

    def test_changed_real_tool_copy_identity_is_rejected(self):
        def change(value):
            value['cases'][0]['realToolCopies']['clang.exe'] = '0' * 64
        with self.changed_record('/native/link-failure/result.json', change):
            with self.assertRaisesRegex(ValueError, 'CACHE_REAL_TOOL_COPIES_CHANGED'):
                self.observations()

    def test_changed_static_runtime_output_is_rejected(self):
        original = Path.read_text
        def changed(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if str(path).replace('\\', '/').endswith('/production/managed/cold.run.stdout.log'):
                return '4,4,4,9\n'
            return value
        with patch.object(Path, 'read_text', changed):
            with self.assertRaisesRegex(ValueError, 'CACHE_ORIGINAL_OUTPUT_CHANGED'):
                self.observations()

    def test_missing_restoration_status_is_rejected(self):
        original = Path.read_text
        def changed(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if str(path).replace('\\', '/').endswith('/production/managed/warm.build.stdout.log'):
                return value.replace('[semantic-cache] loaded;', '[semantic-cache] cold;')
            return value
        with patch.object(Path, 'read_text', changed):
            with self.assertRaisesRegex(ValueError, 'CACHE_RECORDED_STATUS_CHANGED|CACHE_RESTORATION_MISSING'):
                self.observations()


if __name__ == "__main__":
    unittest.main()
