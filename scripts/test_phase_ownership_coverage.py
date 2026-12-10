import copy
import unittest

from phase_ownership_coverage import OwnershipCoverage, require_extension
from phase_responsibility_coverage import ResponsibilityCoverage, partition


class OwnershipCoverageTests(unittest.TestCase):
    def fixture(self):
        ids = ['ownership.test' + str(i) for i in range(57)]
        units = [{'decisionId': name, 'kind': 'original-named-source-registration'
                  if i < 31 else 'original-runtime-and-source-observer',
                  'completed': 1, 'total': 1, 'phaseCompletionCredit': 0}
                 for i, name in enumerate(ids)]
        return {'phase': 'ownership', 'requiredDecisionIds': ids}, units, ids[:31]

    def test_owner_extension_isolated_from_existing_control_cohort(self):
        self.assertEqual(ResponsibilityCoverage.phase_counts, {'control-flow': (22, 11)})
        self.assertEqual(OwnershipCoverage.phase_counts, {'ownership': (57, 31)})
        inventory, units, source = self.fixture()
        self.assertEqual(partition(inventory, units, source,
                         supported=OwnershipCoverage.phase_counts), (57, 31))
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED_PHASE'):
            partition(inventory, units, source)

    def test_owner_missing_duplicate_or_reclassified_runtime_is_rejected(self):
        for mode in ('missing', 'duplicate', 'source'):
            inventory, units, source = self.fixture()
            if mode == 'missing':
                units.pop()
            elif mode == 'duplicate':
                units[-1] = copy.deepcopy(units[0])
            else:
                units[-1]['kind'] = 'original-named-source-registration'
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                partition(inventory, units, source, supported=OwnershipCoverage.phase_counts)

    def test_boolean_completion_and_phase_credit_cannot_promote_owner(self):
        for key, value in [('completed', True), ('phaseCompletionCredit', 1)]:
            inventory, units, source = self.fixture()
            units[0][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'INCOMPLETE_UNIT'):
                partition(inventory, units, source, supported=OwnershipCoverage.phase_counts)

    def test_missing_changed_or_wrong_phase_extension_is_rejected(self):
        reference = {'path': 'scripts/phase_ownership_coverage.py', 'sha256': 'A' * 64}
        require_extension({'phase': 'ownership', 'phaseExtension': reference}, reference)
        for contract in ({'phase': 'ownership'},
                         {'phase': 'control-flow', 'phaseExtension': reference},
                         {'phase': 'ownership', 'phaseExtension': {**reference, 'sha256': 'B' * 64}}):
            with self.subTest(contract=contract), self.assertRaisesRegex(ValueError, 'EXTENSION_CHANGED'):
                require_extension(contract, reference)


if __name__ == '__main__':
    unittest.main()
