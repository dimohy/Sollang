"""Parsing must retain every unchanged C# process and rerun all affected fixtures."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from phase_parsing_reuse import ParsingReuse, same_contract


class ParsingContractTests(unittest.TestCase):
    reference = dict(path="parsing/contract.json", sha256="ab12" * 16)

    def test_native_hex_casing_does_not_change_the_reference(self):
        managed = dict(self.reference, sha256=self.reference["sha256"].upper())
        self.assertTrue(same_contract(self.reference, managed))
        self.assertEqual(self.reference["sha256"], "ab12" * 16)

    def test_changed_digest_is_not_a_case_difference(self):
        self.assertFalse(same_contract(self.reference, dict(self.reference, sha256="AB13" * 16)))

    def test_paths_are_not_normalized_as_hex(self):
        self.assertFalse(same_contract(self.reference, dict(self.reference, path="PARSING/contract.json")))

    def test_extra_metadata_is_not_ignored(self):
        self.assertFalse(same_contract(self.reference, dict(self.reference, old=True)))


class ParsingReuseTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.check = ParsingReuse(Path(__file__).resolve().parents[1])
        self.check.root = self.root
        self.plan = ["first", "second"]
        compiler = self.root / "compiler.dll"
        compiler.write_bytes(b"managed")
        self.compiler = self.link(compiler)
        self.inputs = self.root / "examples/regression/expected"
        self.inputs.mkdir(parents=True)
        self.manifest("first", "a.slg")
        self.manifest("second", "b.slg")
        self.old = self.root / "old"
        self.fresh = self.root / "fresh"
        self.old.mkdir()
        self.fresh.mkdir()
        self.batch = dict(state="passed", total=2, passed=2, phaseFixturePlan=self.plan,
                          compilerSha256=self.compiler["sha256"], commonInputFingerprint="common",
                          results=[dict(Fixture=name, Success=True) for name in self.plan])
        self.origin = dict(wholeFixtureBatch=self.write(self.old / "managed-batch-results.json", self.batch))
        self.reuse = dict(status="passed", total=2, compilerSha256=self.compiler["sha256"],
                          commonInputFingerprint="common", fresh=0, reused=2,
                          cases=[self.process(self.old, name) for name in self.plan])

    def manifest(self, fixture, source):
        (self.inputs / (fixture + ".sources.txt")).write_text(source + "\n", encoding="utf-8")

    def link(self, path):
        return dict(path=path.relative_to(self.root).as_posix(),
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest().upper())

    def write(self, path, data):
        path.write_text(json.dumps(data), encoding="utf-8")
        return self.link(path)

    def process(self, folder, name):
        command = ["pwsh", "-Compiler", str(self.root / "compiler.dll"), "-Fixture", name,
                   "-CommonInputFingerprint", "common", "-OutputDirectory", str(folder)]
        receipt = dict(status="passed", exit=0, processesStopped=True, finishedAtUtc="2026-01-01T00:00:00Z",
                       failure=None, command=command)
        ref = self.write(folder / (name + ".execution.json"), receipt)
        (folder / f"managed-exact-{name}.exe.inputs.sha256").write_text(name, encoding="utf-8")
        return dict(fixture=name, process=ref["path"], processSha256=ref["sha256"],
                    fingerprint=name, reused=folder == self.old)

    def rerun(self, *names):
        self.write(self.fresh / "managed-batch-results.json",
                   dict(self.batch, failed=0, results=[dict(Fixture=n, Success=True) for n in names]))
        for name in names:
            self.reuse["cases"][self.plan.index(name)] = self.process(self.fresh, name)
        self.reuse.update(fresh=len(names), reused=len(self.plan) - len(names))

    def verify(self, *changed):
        touched = self.check.verify_managed_whole(self.origin, self.reuse, self.plan, self.compiler, changed)
        self.check.hashes.finish()
        return touched

    def test_all_inputs_unchanged(self):
        self.assertEqual(self.verify(), set())

    def test_only_changed_fixture_rebuilt(self):
        self.rerun("first")
        self.assertEqual(self.verify("a.slg"), {str(self.root / "a.slg").casefold()})

    def test_all_dependents_rebuilt(self):
        self.manifest("second", "a.slg")
        self.rerun(*self.plan)
        self.assertEqual(self.verify("a.slg"), {str(self.root / "a.slg").casefold()})

    def test_one_dependent_omitted(self):
        self.manifest("second", "a.slg")
        self.rerun("first")
        with self.assertRaisesRegex(ValueError, "PARSING_REUSE_SCOPE"):
            self.verify("a.slg")

    def test_unknown_input_cannot_hide_behind_known_change(self):
        self.rerun("first")
        with self.assertRaisesRegex(ValueError, "PARSING_UNSCOPED_INPUT_CHANGE"):
            self.verify("a.slg", "unknown.slg")

    def test_unexpected_run_for_unchanged_input(self):
        self.rerun("second")
        with self.assertRaisesRegex(ValueError, "PARSING_REUSE_SCOPE"):
            self.verify()

    def test_other_directory_cannot_replace_original(self):
        self.reuse["cases"][0] = dict(self.process(self.fresh, "first"), reused=True)
        with self.assertRaisesRegex(ValueError, "PARSING_WHOLE_OUTPUT_BOUNDARY"):
            self.verify()

    def test_receipt_changed_after_run(self):
        self.reuse["cases"][1]["fingerprint"] = "other"
        with self.assertRaisesRegex(ValueError, "PARSING_WHOLE_FIXTURE_FINGERPRINT"):
            self.verify()

    def test_duplicate_prior_row(self):
        self.batch["results"].append(self.batch["results"][0])
        self.origin["wholeFixtureBatch"] = self.write(self.old / "managed-batch-results.json", self.batch)
        with self.assertRaisesRegex(ValueError, "PARSING_PRIOR_BATCH"):
            self.verify()

    def test_missing_process_is_not_an_empty_change_set(self):
        self.reuse["cases"].pop()
        with self.assertRaisesRegex(ValueError, "PARSING_REUSE_BATCH"):
            self.verify()

    def test_reuse_flag_requires_boolean(self):
        self.reuse["cases"][0]["reused"] = "false"
        with self.assertRaisesRegex(ValueError, "PARSING_REUSE_SCOPE"):
            self.verify()

    def test_counts_require_integers(self):
        self.reuse["fresh"] = False
        with self.assertRaisesRegex(ValueError, "PARSING_REUSE_SCOPE"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
