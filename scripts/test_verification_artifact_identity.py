"""Historical compiler identity never substitutes for live source-file bytes."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from completed_artifact_plan import RETAINED_OUTPUT


class ArtifactIdentityTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'Windows paths')
    def test_archive_of_a_former_output_folder_is_read_where_it_is_kept(self):
        helper = Path(__file__).with_name('verification-artifact-identity.ps1').resolve()
        command = r"""
$ErrorActionPreference = 'Stop'; Set-StrictMode -Version Latest
$request = $input | ConvertFrom-Json
. $request.helper
$recorded = Get-CompilerEvidenceHash -RepositoryRoot $request.root -LiteralPath $request.archive -ArchivedNativeBuild
$paths = @($request.names | ForEach-Object {
    try { Resolve-CompilerEvidencePath -RepositoryRoot $request.root -LiteralPath $_ } catch { $_.Exception.Message } })
@{ recorded = $recorded; paths = $paths } | ConvertTo-Json -Depth 4
"""
        # The Python side answers the same names in test_completed_artifacts.py.
        table = json.loads(Path(__file__).with_name('contracts').joinpath('fixtures/former-names.json').read_text(encoding='utf-8'))
        names = [*table['moved'], *table['other'], *table['refused']]
        archive = 'C:/Users/someone/AppData/Local/Sollang/run/compiler.exe'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            folder = root / RETAINED_OUTPUT / 'run'
            folder.mkdir(parents=True)
            (folder / 'result.json').write_text(json.dumps({
                'schemaVersion': 1, 'status': 'passed', 'inputsStable': True, 'compilerSha256': 'B' * 64,
                'inputFingerprint': 'A' * 64, 'finalInputFingerprint': 'A' * 64,
                'compilerSourceCount': 145, 'stdlibSourceCount': 144}), encoding='utf-8')
            result = subprocess.run([shutil.which('pwsh') or 'pwsh', '-NoProfile', '-Command', command],
                input=json.dumps({'helper': str(helper), 'root': str(root), 'archive': archive, 'names': names}),
                capture_output=True, text=True, encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data['recorded']['IdentitySource'], 'recorded-native-build')
            self.assertEqual(data['recorded']['Hash'], 'B' * 64)
            self.assertEqual(Path(data['recorded']['Evidence']), folder / 'result.json')
            self.assertEqual(len(data['paths']), len(names))
            for name, path in zip(names, data['paths']):
                with self.subTest(name=name):
                    if name in table['refused']:
                        self.assertIn('ARTIFACT_HISTORICAL_PATH_INVALID', path)
                    else:
                        place = root / table['moved'].get(name, name)
                        self.assertEqual(Path(path), Path(os.path.abspath(place)))

    def test_live_and_recorded_identities_and_forbidden_archives(self):
        helper = Path(__file__).with_name("verification-artifact-identity.ps1").resolve()
        command = r"""
$ErrorActionPreference = 'Stop'; Set-StrictMode -Version Latest
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$request = $input | ConvertFrom-Json
. $request.helper
Get-CompilerEvidenceHash -RepositoryRoot $request.root -LiteralPath $request.path -ArchivedNativeBuild:$request.archive | ConvertTo-Json
"""
        for name in ["live", "recorded", "no-authority", "failed", "drift", "unstable", "bad-hash", "source", "outside"]:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                folder = root / "artifacts/build"
                folder.mkdir(parents=True)
                path = folder / "compiler.exe"
                record = {"schemaVersion": 1, "status": "passed", "inputsStable": True, "compilerSha256": "B" * 64,
                          "inputFingerprint": "A" * 64, "finalInputFingerprint": "A" * 64,
                          "compilerSourceCount": 145, "stdlibSourceCount": 144}
                if name == "live": path.write_bytes(b"actual bytes")
                if name == "failed": record["status"] = "failed"
                if name == "drift": record["finalInputFingerprint"] = "C" * 64
                if name == "unstable": record["inputsStable"] = False
                if name == "bad-hash": record["compilerSha256"] = "unknown"
                if name == "source": path = folder / "source.slg"
                if name == "outside": path = root / "compiler.exe"
                (path.parent / "result.json").write_text(json.dumps(record), encoding="utf-8")
                result = subprocess.run([shutil.which("pwsh") or "pwsh", "-NoProfile", "-Command", command],
                    input=json.dumps({"helper": str(helper), "root": str(root), "path": str(path),
                                      "archive": name != "no-authority"}),
                    capture_output=True, text=True, encoding="utf-8", timeout=30)
                allowed = name in ("live", "recorded")
                self.assertEqual(result.returncode == 0, allowed, result.stderr or result.stdout)
                if allowed:
                    data = json.loads(result.stdout)
                    self.assertEqual(data["IdentitySource"], "live-bytes" if name == "live" else "recorded-native-build")
                    if name == "recorded": self.assertEqual(data["Hash"], "B" * 64)


if __name__ == "__main__":
    unittest.main()
