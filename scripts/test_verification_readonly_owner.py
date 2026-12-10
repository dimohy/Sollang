import unittest

from verification_readonly_owner import indexed_drop_mutant, managed, native


FRAME = '%sollang.struct.Frame'
OWNER = '%sollang.struct.Owner'
DROP = '  call void @sollang_drop_owner(' + OWNER + ' %parent)\n'
LLVM = '''%sollang.struct.Frame = type { i32, ptr }
%sollang.struct.Owner = type { ptr }
define void @sollang_drop_frame(%sollang.struct.Frame %value) {
  ret void
}
define void @sollang_drop_owner(%sollang.struct.Owner %value) {
  ret void
}
declare void @sollang_runtime_print_i32(i32)
define i32 @sollang_start() {
  %parent = insertvalue %sollang.struct.Owner poison, ptr null, 0
  %data = extractvalue %sollang.struct.Owner %parent, 0
  %slot = getelementptr %sollang.struct.Frame, ptr %data, i64 0
  %item = load %sollang.struct.Frame, ptr %slot, align 8
  call void @sollang_runtime_print_i32(i32 5)
  call void @sollang_runtime_print_i32(i32 7)
  call void @sollang_drop_owner(%sollang.struct.Owner %parent)
  ret i32 0
}
'''


class ReadonlyOwnerTests(unittest.TestCase):
    def reject(self, text, code):
        with self.assertRaisesRegex(ValueError, '^' + code + '$'):
            native(text)

    def test_complete_parent_drops_after_final_read(self):
        self.assertEqual(native(LLVM)['completeOwnerDrops'], 1)

    def test_original_type_correct_indexed_drop_mutation_is_rejected(self):
        mutant = indexed_drop_mutant(LLVM)
        self.assertIn('call void @sollang_drop_frame(' + FRAME + ' %item)', mutant)
        self.reject(mutant, 'READONLY_INDEXED_VALUE_DROP')

    def test_freeze_cannot_hide_indexed_item_drop(self):
        text = LLVM.replace(DROP, '  %alias = freeze ' + FRAME + ' %item\n'
                            '  call void @sollang_drop_frame(' + FRAME + ' %alias)\n' + DROP)
        self.reject(text, 'READONLY_INDEXED_VALUE_DROP')

    def test_parent_alias_preserves_complete_owner(self):
        text = LLVM.replace(DROP, '  %alias = freeze ' + OWNER + ' %parent\n'
                            + DROP.replace('%parent)', '%alias)'))
        self.assertEqual(native(text)['completeOwnerDrops'], 1)

    def test_parent_drop_before_final_scalar_output_is_rejected(self):
        text = LLVM.replace(DROP, '').replace(
            '  call void @sollang_runtime_print_i32(i32 7)',
            DROP + '  call void @sollang_runtime_print_i32(i32 7)')
        self.reject(text, 'READONLY_EARLY_PARENT_DROP')

    def test_two_complete_parent_drops_are_rejected(self):
        self.reject(LLVM.replace(DROP, DROP + DROP), 'READONLY_COMPLETE_OWNER_DROP_COUNT')

    def test_missing_parent_drop_is_rejected(self):
        self.reject(LLVM.replace(DROP, ''), 'READONLY_COMPLETE_OWNER_DROP_COUNT')

    def test_unrelated_owner_does_not_satisfy_parent_drop(self):
        text = LLVM.replace(DROP, '  %other = insertvalue ' + OWNER + ' poison, ptr null, 0\n'
                            + DROP.replace('%parent)', '%other)'))
        self.reject(text, 'READONLY_OWNER_NOT_INDEX_PARENT')

    def test_unrelated_function_cannot_supply_program_evidence(self):
        self.reject(LLVM.replace('@sollang_start()', '@other()'), 'READONLY_PROGRAM_ENTRY')

    def test_indexed_load_cannot_be_omitted(self):
        text = LLVM.replace('  %item = load ' + FRAME + ', ptr %slot, align 8\n', '')
        self.reject(text, 'READONLY_INDEXED_VALUE_MISSING')

    def test_managed_original_guard_accepts_local_unnamed_addr(self):
        text = LLVM.replace('%item', '%dynamic_inline_item1').replace(
            'define i32 @sollang_start() {',
            'define dso_local i32 @sollang_start() local_unnamed_addr {')
        self.assertTrue(managed(text)['noIndexedValueDrop'])

    def test_encoded_drop_symbol_cannot_hide_managed_indexed_drop(self):
        text = indexed_drop_mutant(LLVM).replace('%item', '%dynamic_inline_item1')
        text = text.replace('@sollang_drop_frame', r'@"sollang_\64rop_frame"')
        with self.assertRaisesRegex(ValueError, '^READONLY_INDEXED_VALUE_DROP$'):
            managed(text)

    def test_control_requires_an_actual_type_matching_drop_helper(self):
        with self.assertRaisesRegex(ValueError, '^READONLY_INDEXED_DROP_HELPER_MISSING_OR_AMBIGUOUS$'):
            indexed_drop_mutant(LLVM.replace('@sollang_drop_frame', '@unrelated_frame'))


if __name__ == '__main__':
    unittest.main()
