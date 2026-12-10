"""Suspend/resume contracts must hold for every generic copy, not only stdout."""
import unittest
from verification_async_workers import (validate_worker_contract, validate_workers,
    validate_runtime_selection_contract, validate_runtime_selection)


SPEC = dict(sourceSymbol=1, copies=2, resumeStates=[1, 2])


def worker(index, states=(1, 2)):
    dispatch = ' '.join(f'i32 {state}, label %async_resume{state}' for state in states)
    labels = ''.join(f'async_resume{state}:\n  call void @sollang_task_park_on(ptr %control, ptr null)\n'
                     for state in states)
    return (f'define i1 @sollang_m144_s1_g{index}_async_worker(ptr %control) {{\n'
            f'  switch i32 %async_resume_state, label %async_state_invalid [ i32 0, label %async_state_start {dispatch} ]\n'
            f'{labels}  ret i1 true\n}}\n')


class GenericWorkerContractTests(unittest.TestCase):
    def test_all_copies_suspend(self):
        self.assertEqual([row['resumeStates'] for row in validate_workers(worker(10) + worker(20), SPEC)], [[1, 2], [1, 2]])

    def test_first_copy_blocking_join_is_not_success(self):
        with self.assertRaisesRegex(ValueError, 'RESUME_STATES_MISMATCH'):
            validate_workers(worker(10, ()) + worker(20), SPEC)

    def test_missing_copy(self):
        with self.assertRaisesRegex(ValueError, 'COPY_COUNT_MISMATCH'):
            validate_workers(worker(20), SPEC)

    def test_missing_resume_label(self):
        with self.assertRaisesRegex(ValueError, 'RESUME_LABEL_MISSING'):
            validate_workers((worker(10) + worker(20)).replace('async_resume1:\n', '', 1), SPEC)

    def test_dispatch_without_actual_park(self):
        with self.assertRaisesRegex(ValueError, 'PARK_COUNT_MISMATCH'):
            validate_workers((worker(10) + worker(20)).replace('call void @sollang_task_park_on(', 'call void @other(', 1), SPEC)

    def test_noncanonical_state_contract(self):
        with self.assertRaisesRegex(ValueError, 'CONTRACT_INVALID'):
            validate_worker_contract(dict(sourceSymbol=1, copies=2, resumeStates=[2, 1]))

    def test_bool_is_not_a_numeric_contract(self):
        with self.assertRaisesRegex(ValueError, 'CONTRACT_INVALID'):
            validate_worker_contract(dict(sourceSymbol=True, copies=2, resumeStates=[1]))

    def test_crlf_has_same_contract(self):
        self.assertEqual(len(validate_workers((worker(10) + worker(20)).replace('\n', '\r\n'), SPEC)), 2)


class CanonicalWorkerTests(unittest.TestCase):
    SPEC = dict(sourceQualifiedName='probes.example.format', copies=2, resumeStates=[1, 2])

    @staticmethod
    def worker(index, managed=False):
        name = 'sollang_fn_$' + f'probes.example.format${index}'.encode().hex().upper()
        text = worker(index).replace(f'sollang_m144_s1_g{index}', name)
        text = text.replace('define i1', 'define internal i1')
        if managed:
            text = text.replace('(ptr %control) {', '(ptr %control) #0 {')
            text = text.replace('%async_resume_state,', '%async_resume_state7,')
            text = text.replace('%async_state_invalid', '%bb_async_state_invalid3')
            text = text.replace('%async_state_start', '%bb_async_state_start0')
            text = text.replace('async_resume1', 'bb_async_cfg_resume1').replace('async_resume2', 'bb_async_cfg_resume2')
        return text

    def test_native_and_managed_names_preserve_all_worker_conditions(self):
        for managed in (False, True):
            with self.subTest(managed=managed):
                rows = validate_workers(self.worker(2, managed) + self.worker(3, managed), self.SPEC)
                self.assertEqual([r['parkCount'] for r in rows], [2, 2])
                self.assertEqual([r['resumeStates'] for r in rows], [[1, 2], [1, 2]])

    def test_exact_source_and_generic_instances_are_required(self):
        text = self.worker(2) + self.worker(3)
        for replacement in ('probes.other.format', 'probes.example.formatExtra'):
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, 'COPY_COUNT'):
                validate_workers(text, dict(self.SPEC, sourceQualifiedName=replacement))
        plain = self.worker(2).replace('666F726D61742432', '666F726D6174')
        with self.assertRaisesRegex(ValueError, 'COPY_COUNT'):
            validate_workers(plain + self.worker(3), self.SPEC)

    def test_missing_or_duplicate_instance_is_not_two_copies(self):
        for text in (self.worker(2), self.worker(2) * 2):
            with self.subTest(text=text[:80]), self.assertRaisesRegex(ValueError, 'COPY_COUNT'):
                validate_workers(text, self.SPEC)

    def test_canonical_first_copy_cannot_block_or_skip_a_resume_or_park(self):
        text = self.worker(2) + self.worker(3)
        changes = [('i32 2, label %async_resume2', '', 'RESUME_STATES'),
                   ('async_resume1:\n', '', 'RESUME_LABEL'),
                   ('call void @sollang_task_park_on(', 'call void @other(', 'PARK_COUNT'),
                   ('label %async_resume2', 'label %async_resume1', 'RESUME_STATES'),
                   ('switch i32 %async_resume_state', 'switch i32 %other', 'DISPATCH')]
        for before, after, failure in changes:
            with self.subTest(failure=failure), self.assertRaisesRegex(ValueError, failure):
                validate_workers(text.replace(before, after, 1), self.SPEC)

    def test_ambiguous_or_invalid_selector_cannot_fall_back(self):
        for spec in (dict(self.SPEC, sourceSymbol=1), dict(self.SPEC, sourceQualifiedName=''),
                     dict(self.SPEC, sourceQualifiedName='probes..format'),
                     dict(self.SPEC, sourceQualifiedName='probes.example.format$2'),
                     dict(self.SPEC, ignored=True)):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, 'CONTRACT_INVALID'):
                validate_worker_contract(spec)


class RuntimeSelectionTests(unittest.TestCase):
    @staticmethod
    def module(file_worker, io_completion):
        text = ''
        if file_worker:
            text += 'define internal void @sollang_file_worker_run(ptr %context) #0 {\n  ret void\n}\n'
            text += ''.join('@sollang_' + name + ' = internal global i64 0\n' for name in
                            ('file_request_head', 'file_worker_started', 'file_worker_stopping'))
        if io_completion:
            text += 'define internal void @sollang_io_push_completion(ptr %control) #0 {\n  ret void\n}\n'
            text += '@sollang_io_completion_head = internal global ptr null\n'
        return text

    def test_file_socket_and_scheduler_boundaries(self):
        for file_worker, io_completion in ((True, True), (False, True), (False, False)):
            with self.subTest(file=file_worker, io=io_completion):
                observed = validate_runtime_selection(self.module(file_worker, io_completion),
                    dict(fileWorker=file_worker, ioCompletion=io_completion))
                self.assertEqual(observed['sollang_file_worker_run'], int(file_worker))

    def test_dormant_file_worker_is_not_socket_only(self):
        with self.assertRaisesRegex(ValueError, 'SELECTION_MISMATCH:sollang_file_worker_run'):
            validate_runtime_selection(self.module(True, True), dict(fileWorker=False, ioCompletion=True))

    def test_references_do_not_supply_definitions(self):
        text = 'call void @sollang_io_push_completion(ptr null)\n'
        with self.assertRaisesRegex(ValueError, 'SELECTION_MISMATCH'):
            validate_runtime_selection(text, dict(fileWorker=False, ioCompletion=True))

    def test_duplicate_definitions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'SELECTION_MISMATCH'):
            validate_runtime_selection(self.module(False, True) * 2, dict(fileWorker=False, ioCompletion=True))

    def test_globals_are_part_of_selection(self):
        text = self.module(False, True) + '@sollang_file_worker_started = internal global i1 false\n'
        with self.assertRaisesRegex(ValueError, 'SELECTION_MISMATCH:sollang_file_worker_started'):
            validate_runtime_selection(text, dict(fileWorker=False, ioCompletion=True))

    def test_invalid_or_incomplete_contract_is_rejected(self):
        for spec in ({}, dict(fileWorker=1, ioCompletion=True), dict(fileWorker=True, ioCompletion=False)):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, 'CONTRACT_INVALID'):
                validate_runtime_selection_contract(spec)


if __name__ == '__main__':
    unittest.main()
