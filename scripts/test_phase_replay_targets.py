"""Mutation tests for current platform observations."""
from types import SimpleNamespace
import unittest

from phase_replay_targets import check_cache, original_windows_run, stderr_arguments


def mixed(seq, side, case='mixed-3'):
    args = ['expected.txt', '--expected-exit=1', '--eprint-statuses=' + seq]
    return stderr_arguments({'id': case, 'host': seq}, args, side)


def samples():
    names = ['cold', 'exact', 'body-change', 'type-change', 'corrupt', 'fresh', 'kept']
    return [dict(id=k, reused=r, units=4, beta={'implementation': int(i >= 3)},
                 rejectedCacheSha256='F' * 64 if i == 4 else None)
            for i, (k, r) in enumerate(zip(names, (0, 4, 1, 0, 0, 0, 0), strict=True))]


class TargetReplayTests(unittest.TestCase):
    def test_mixed_newline(self):
        self.assertEqual(mixed('2,-1,1,1,1,1,0', 'managed'), mixed('2,-1,0', 'selfhost'))

    def test_substituting_other_emitter(self):
        for data, side in [('2,-1,0', 'managed'), ('2,-1,1,1,1,1,0', 'selfhost')]:
            with self.subTest(side=side), self.assertRaisesRegex(ValueError, 'REPLAY_STDERR_WRITES'):
                mixed(data, side)

    def test_body_for_final_line_break(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_STDERR_WRITES'):
            mixed('2,0,1', 'selfhost')

    def test_wrong_host_values(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_STDERR_WRITES'):
            stderr_arguments({'id': 'mixed-2', 'host': '2,0,1'}, ['--eprint-statuses=2,-1,1'], 'selfhost')

    def test_original_cache_pattern(self):
        check_cache(samples())

    def test_corrupt_cache_reused(self):
        rows = samples()
        rows[4]['reused'] = 1
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_COUNTS'):
            check_cache(rows)

    def test_missing_damaged_artifact(self):
        rows = samples()
        rows[4]['rejectedCacheSha256'] = None
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_INVALIDATION'):
            check_cache(rows)

    def test_unmodified_dependent_key(self):
        rows = samples()
        rows[3]['beta'] = rows[2]['beta']
        with self.assertRaisesRegex(ValueError, 'REPLAY_CACHE_INVALIDATION'):
            check_cache(rows)

    def test_reject_external_substitute(self):
        with self.assertRaisesRegex(ValueError, 'REPLAY_WINDOWS_ORIGIN'):
            original_windows_run(SimpleNamespace(), {'path': 'other/result.json'}, 'cache', 'native')


if __name__ == '__main__':
    unittest.main()
