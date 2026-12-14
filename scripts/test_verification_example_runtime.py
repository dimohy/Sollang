import hashlib
import tempfile
import unittest
from pathlib import Path

from verification_example_runtime import (
    NATIVE_INTEROP_CASES, NATIVE_INTEROP_DLL, pin_windows_runtime_inputs,
)


ROOT = Path(__file__).resolve().parents[1]


class WindowsRuntimeInputsTests(unittest.TestCase):
    def test_direct_native_programs_match_the_runtime_contract(self):
        # A declaration in a sample string must not turn a parser probe into
        # a runtime dependency. Check the actual top-level fixture declarations.
        declared = {
            source.stem for source in (ROOT / 'examples/regression').glob('*.slg')
            if any(line.startswith(b'native ') and b'artifacts/native-interop/native_fixture' in line
                   for line in source.read_bytes().removeprefix(b'\xef\xbb\xbf').splitlines())
        }
        self.assertEqual(declared, NATIVE_INTEROP_CASES)

    def test_selection_and_replay_use_the_execution_root(self):
        (ROOT / 'artifacts').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / 'artifacts') as temp:
            root = Path(temp)
            pins = {}
            pin_windows_runtime_inputs(root, ['591-selfhost-native-declaration-ast'], pins)
            self.assertEqual(pins, {})
            dll = root / NATIVE_INTEROP_DLL
            for name in NATIVE_INTEROP_CASES:
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'CATALOG_NATIVE_FIXTURE_REQUIRED'):
                    pin_windows_runtime_inputs(root, iter([name]), pins)
            dll.parent.mkdir(parents=True)
            dll.touch()
            with self.assertRaisesRegex(ValueError, 'CATALOG_NATIVE_FIXTURE_REQUIRED'):
                pin_windows_runtime_inputs(root, NATIVE_INTEROP_CASES, pins)
            dll.write_bytes(b'original')
            pin_windows_runtime_inputs(root, NATIVE_INTEROP_CASES, pins)
            expected = {str(dll): hashlib.sha256(b'original').hexdigest().upper()}
            self.assertEqual(pins, expected)
            dll.write_bytes(b'modified')
            with self.assertRaisesRegex(ValueError, 'CATALOG_NATIVE_FIXTURE_DRIFT'):
                pin_windows_runtime_inputs(root, NATIVE_INTEROP_CASES, pins)
            self.assertEqual(pins, expected)


if __name__ == '__main__':
    unittest.main()
