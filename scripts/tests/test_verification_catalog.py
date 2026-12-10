"""The suite front end must select one existing workflow without replaying it."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS = ROOT / "artifacts"
FRONT = ROOT / "scripts/verification.ps1"


class VerificationCatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="verification-catalog-tests-", dir=ARTIFACTS)).resolve()
        self.assertTrue(self.directory.is_relative_to(ARTIFACTS.resolve()))
        self.plan = self.directory / "workflow.json"
        self.state = self.directory / "state.json"
        self.index = self.directory / "index.json"
        seed = self.directory / "input.txt"
        seed.write_text("owned test fixture", encoding="utf-8")
        command = dict(executable=sys.executable, args=["-c", "print('catalog-dispatch-ok')"],
                       cwd=str(ROOT), label="catalog fixture", timeoutMs=5000)
        stage = dict(id="act", inputs=[str(seed)], actions=[command],
                     checks=[dict(id="fixture", command=command)], repairs=[], maxAttempts=1, maxDurationMs=10000)
        self.definition = dict(schemaVersion=1, runId="verification-catalog-fixture", task=dict(kind="simple-task", summary="catalog routing fixture"),
                               workflowId="simple-task", selectionReason="Test one existing workflow dispatch without a compiler build.",
                               scopeAuthorized=True, omittedStages=[], stages=[stage, dict(stage, id="verify", actions=[])])
        self.plan.write_text(json.dumps(self.definition), encoding="utf-8")
        self.digest = hashlib.sha256(self.plan.read_bytes()).hexdigest().upper()
        self.binding = dict(id="source-control-flow", plan=dict(path=str(self.plan), sha256=self.digest),
                            state=str(self.state), approvedForExecution=False)
        self.save_index()

    def tearDown(self):
        self.assertTrue(self.directory.resolve().is_relative_to(ARTIFACTS.resolve()))
        shutil.rmtree(self.directory)

    def save_index(self):
        self.index.write_text(json.dumps(dict(schemaVersion=1, suites=[self.binding])), encoding="utf-8")

    def call(self, *args):
        return subprocess.run(["pwsh", "-NoProfile", "-File", str(FRONT), *args], cwd=ROOT,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)

    def run_selected(self):
        return self.call("-Suite", "source-control-flow", "-Index", str(self.index), "-Run")

    def test_lists_unique_named_suites_and_existing_definitions(self):
        result = self.call("-Json")
        self.assertEqual(result.returncode, 0, result.stderr)
        catalog = json.loads(result.stdout.decode("utf-8-sig"))
        ids = [item["id"] for item in catalog["suites"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 15)
        for item in catalog["suites"]:
            for name in item["entryPoints"] + item["definitions"]:
                self.assertTrue((ROOT / name.split("#", 1)[0]).is_file(), name)

    def test_existing_active_completed_and_blocked_runs_are_not_repeated(self):
        for status in ("running", "completed", "blocked"):
            self.state.write_text(json.dumps(dict(runId=self.definition["runId"], planSha256=self.digest, status=status)), encoding="utf-8")
            before = self.state.read_bytes()
            result = self.run_selected()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout.decode("utf-8-sig"))["action"], "existing-run")
            self.assertEqual(self.state.read_bytes(), before)

    def test_unapproved_new_run_is_rejected(self):
        self.assertNotEqual(self.run_selected().returncode, 0)
        self.assertFalse(self.state.exists())

    def test_changed_plan_is_rejected(self):
        self.plan.write_text("{}", encoding="utf-8")
        self.assertNotEqual(self.run_selected().returncode, 0)
        self.assertFalse(self.state.exists())

    def test_foreign_state_is_rejected(self):
        self.state.write_text(json.dumps(dict(runId="other", planSha256=self.digest, status="completed")), encoding="utf-8")
        self.assertNotEqual(self.run_selected().returncode, 0)

    def test_unknown_suite_and_unresolved_scope_are_rejected(self):
        self.assertNotEqual(self.call("-Suite", "unknown").returncode, 0)
        self.assertNotEqual(self.call("-Suite", "target-windows-link", "-Run").returncode, 0)

    def test_record_outside_artifacts_is_rejected(self):
        self.assertNotEqual(self.call("-Suite", "source-control-flow", "-Index", str(ROOT / "README.md"), "-Run").returncode, 0)
        self.binding["state"] = str(ROOT / "outside-state.json")
        self.save_index()
        self.assertNotEqual(self.run_selected().returncode, 0)
        self.assertFalse((ROOT / "outside-state.json").exists())

    def test_prepared_workflow_dispatches_once_and_second_call_only_reads(self):
        self.binding["approvedForExecution"] = True
        self.save_index()
        first = self.run_selected()
        self.assertEqual(first.returncode, 0, first.stderr)
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state["status"], "completed")
        before = self.state.read_bytes()
        second = self.run_selected()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(second.stdout.decode("utf-8-sig"))["action"], "existing-run")
        self.assertEqual(self.state.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
