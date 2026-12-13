import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "event_stream_lifecycle", Path(__file__).with_name("verify-event-stream-lifecycle.py"))
lifecycle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lifecycle)


class JoinContextTests(unittest.TestCase):
    types = """%sollang.event_stream = type { ptr, ptr, ptr }
%sollang.struct.44 = type { i32, %sollang.enum.45 }
%sollang.enum.45 = type { i32, [0 x i64] }
%unused = type { i8 }
"""
    layout = ('{ %sollang.event_stream, %sollang.event_stream, ptr, i32, '
              '[2 x i1], %sollang.struct.44, %sollang.struct.44 }')

    def drop(self, context):
        return ('define internal void @sollang_join_0_drop(ptr %context, i1 %destroy) {\n'
                f'  %runtime = getelementptr {context}, ptr %context, i32 0, i32 2\n'
                '  ret void\n}')

    def test_latest_uses_full_context_and_nested_types_once(self):
        for context in [self.layout, '%sollang.join.0']:
            with self.subTest(context=context):
                module = self.types
                if context.startswith('%'):
                    module += f'{context} = type {self.layout}\n'
                ir = lifecycle.join_module(module + self.drop(context), False)
                self.assertIn(f'@ctx = internal global {context} zeroinitializer', ir)
                self.assertIn(self.drop(context), ir)
                for name in ('event_stream', 'struct.44', 'enum.45'):
                    self.assertEqual(ir.count(f'%sollang.{name} = type '), 1)
                self.assertNotIn('%unused', ir)

    def test_missing_cached_type_fails_before_clang(self):
        module = self.types.partition('%sollang.enum.45 = type')[0] + self.drop(self.layout)
        with self.assertRaisesRegex(ValueError, 'MISSING_JOIN_TYPE: %sollang.enum.45'):
            lifecycle.join_module(module, True)

    def test_inconsistent_context_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'EXACT_SINGLE_MOUSE_JOIN_CONTEXT_REQUIRED'):
            lifecycle.join_context(self.types, self.drop(self.layout) + self.drop('%sollang.join.0'))


class PlatformSelectionTests(unittest.TestCase):
    def test_windows_does_not_require_a_linux_module(self):
        self.assertEqual(
            lifecycle.selected_modules("windows", Path("windows.ll"), None),
            {"windows": Path("windows.ll").resolve()})

    def test_all_keeps_both_modules_in_original_order(self):
        self.assertEqual(list(lifecycle.selected_modules(
            "all", Path("windows.ll"), Path("linux.ll"))), ["windows", "linux"])

    def test_all_still_requires_linux(self):
        with self.assertRaisesRegex(ValueError, "PUBLIC_MODULE_REQUIRED: linux"):
            lifecycle.selected_modules("all", Path("windows.ll"), None)

    def test_unselected_module_is_not_silently_ignored(self):
        with self.assertRaisesRegex(ValueError, "UNSELECTED_PUBLIC_MODULE: linux"):
            lifecycle.selected_modules("windows", Path("windows.ll"), Path("linux.ll"))

    def test_linux_can_be_selected_explicitly(self):
        self.assertEqual(list(lifecycle.selected_modules(
            "linux", None, Path("linux.ll"))), ["linux"])

    def plan(self, platforms):
        with patch.object(lifecycle, "mouse_module", return_value="mouse") as mouse, \
                patch.object(lifecycle, "join_module", return_value="join") as join:
            cases = lifecycle.lifecycle_cases({p: "llvm" for p in platforms})
        return cases, mouse, join

    def test_windows_keeps_all_six_existing_controls(self):
        cases, mouse, join = self.plan(["windows"])
        self.assertEqual([name for name, _ in cases], [
            "windows-value-normal", "windows-value-cancel-at-return",
            "windows-closed-normal", "windows-closed-cancel-at-return",
            "windows-join-destroy", "windows-join-cancel"])
        self.assertEqual(mouse.call_count, 4)
        self.assertEqual(join.call_count, 2)

    def test_all_keeps_twelve_controls(self):
        cases, mouse, join = self.plan(["windows", "linux"])
        self.assertEqual(len(cases), 12)
        self.assertEqual(len({name for name, _ in cases}), 12)
        self.assertEqual(mouse.call_count, 8)
        self.assertEqual(join.call_count, 4)


if __name__ == "__main__":
    unittest.main()
