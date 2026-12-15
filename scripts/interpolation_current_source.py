"""Validate current source identity while retaining historical focused behavior."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "scripts/contracts/interpolation-semantic-parity.json"
DOCUMENTS = frozenset(("docs/SPEC.md", "docs/AI_SLG_BEST_PRACTICES.md"))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def source_identity(relative: str, managed: dict, paired: dict) -> dict:
    """Pin documentation independently. Both runs must cover every compiler or fixture source."""
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT) or not path.is_file() or path.relative_to(ROOT).as_posix() != relative:
        raise ValueError(f"CURRENT_SOURCE_PATH_INVALID:{relative}")
    document = relative in DOCUMENTS
    if not document and path.suffix not in (".cs", ".slg"):
        raise ValueError(f"CURRENT_SOURCE_KIND_INVALID:{relative}")
    digest = sha(path)
    key = str(path)
    for role, inputs in (("managed", managed), ("paired", paired)):
        if document and key not in inputs:
            continue
        if inputs.get(key) != digest:
            raise ValueError(f"CURRENT_SOURCE_NOT_BOUND_TO_PAIR:{relative}:{role}")
    return {"path": relative, "sha256": digest, "kind": "document" if document else "paired-source"}


def validate_sources(paths: list[str] | tuple[str, ...], *, contract_path: Path = CONTRACT) -> None:
    from context_suite_evidence import suite_required_inputs, validate_focused_suite
    contract = json.loads(contract_path.read_text(encoding='utf-8-sig'))
    proof = json.loads((ROOT / contract['currentSourceProofEvidence']).read_text(encoding="utf-8-sig"))
    assert proof['schemaVersion'] == 2
    fixture_path = ROOT / proof["fixtureProof"]
    fixture = json.loads(fixture_path.read_text(encoding="utf-8-sig"))
    assert proof["status"] == fixture["status"] == "passed"
    assert sha(fixture_path) == proof["fixtureProofSha256"]
    compiler = Path(fixture['currentCompiler']).resolve()
    assert sha(compiler) == proof['selfhostCompilerSha256'] == fixture['currentCompilerSha256']
    if "suitePairedResult" in proof:
        pair_input_hashes, managed_input_hashes = validate_suite_pair(proof, fixture)
        subprocess.run([sys.executable, str(ROOT / "scripts/verify-context-fixture-source-closure.py"),
                        "--receipt", str(fixture_path)], cwd=ROOT, check=True)
    else:
        pair_path = (ROOT / proof["pairResult"]).resolve()
        pair = json.loads(pair_path.read_text(encoding="utf-8-sig"))
        managed_path = (ROOT / proof['managedResult']).resolve()
        managed = json.loads(managed_path.read_text(encoding='utf-8-sig'))
        assert pair["status"] == "passed" and pair["inputsStable"] and pair["processesStopped"]
        assert sha(pair_path) == proof["pairResultSha256"]
        assert sha(managed_path) == proof['managedResultSha256']
        assert len(fixture['focusedSuiteProofs']) == 1
        references = fixture['focusedSuiteProofs'][0]
        assert (ROOT / references['paired']['path']).resolve() == pair_path
        assert (ROOT / references['managed']['path']).resolve() == managed_path
        validate_focused_suite(ROOT, references, compiler,
            suite_required_inputs(ROOT, fixture['currentSourceHashes'], fixture['currentManifestHashes']))
        pair_input_hashes, managed_input_hashes = pair["inputHashes"], managed["inputHashes"]
    entries = {row["path"]: row for row in proof["sources"]}
    assert len(entries) == len(proof["sources"])
    assert set(entries) == set(proof['historicalDriftPaths'])
    assert set(paths).issubset(entries)
    for relative, entry in entries.items():
        current = source_identity(relative, managed_input_hashes, pair_input_hashes)
        if any(entry.get(key) != value for key, value in current.items()):
            raise ValueError(f"CURRENT_SOURCE_IDENTITY_MISMATCH:{relative}")


def validate_suite_pair(proof: dict, fixture: dict) -> tuple[dict, dict]:
    from context_suite_evidence import SUITE, FIXTURES

    path = (ROOT / proof["suitePairedResult"]).resolve()
    assert path.is_relative_to(ROOT / "artifacts") and sha(path) == proof["suitePairedResultSha256"]
    assert [(ROOT / entry).resolve() for entry in fixture["suitePairedProofs"]] == [path]
    result = json.loads(path.read_text(encoding="utf-8-sig"))
    assert result["status"] == "passed" and result["inputsStable"] and result["processesStopped"]
    assert result["completed"] == result["total"] == 1
    start, end = result["inputHashesStart"], result["inputHashesEnd"]
    assert start == end
    assert all(sha(Path(source)) == digest for source, digest in start.items())
    runs = result["runs"]
    assert len(runs) == 2 and {row["compiler"] for row in runs} == {"managed", "selfhost"}
    expected = (ROOT / f"examples/regression/expected/{SUITE}.stdout.txt").read_text(encoding="utf-8-sig")
    lines = expected.splitlines()
    assert all(lines.count(f"{name}:begin") == lines.count(f"{name}:end") == 1 for name in FIXTURES)
    for run in runs:
        assert run["fixture"] == SUITE
        assert all(run[key] == 0 for key in ("buildExit", "llvmAsExit", "directCallExit", "nativeExit"))
        prefix = path.parent / f"{SUITE}.{run['compiler']}.native"
        assert prefix.with_name(prefix.name + ".stdout.txt").read_text(encoding="utf-8-sig") == expected
        assert not prefix.with_name(prefix.name + ".stderr.txt").read_bytes()
    return start, end


def historical_compiler_hash(value: str, *, build_record: str | None = None,
                             contract_path: Path = CONTRACT) -> str:
    """Use the existing explicit archived-native-build identity authority."""
    path = (ROOT / value).resolve()
    if path.is_file():
        return sha(path)
    if build_record is not None:
        # Explicit immutable snapshot of an existing historical build receipt.
        # Do not send a relocated external junction to the destructive lifecycle.
        contract = json.loads(contract_path.read_text(encoding='utf-8-sig'))
        entry = contract['historicalNativeBuildRecords'][build_record]
        archive = (ROOT / entry['record']).resolve()
        assert archive.is_relative_to((ROOT / 'artifacts').resolve())
        assert archive.name == 'result.json' and sha(archive) == entry['sha256']
        assert Path(build_record).resolve().parent / 'compiler.exe' == path
        record = json.loads(archive.read_text(encoding='utf-8-sig'))
        assert record['compilerSha256'] == entry['compilerSha256']
        # The shared authority below still validates successful, stable build
        # fingerprints and source counts. This is a recorded identity only.
        path = archive.parent / 'compiler.exe'
    quote = lambda text: "'" + str(text).replace("'", "''") + "'"
    script = (". " + quote(ROOT / 'scripts/verification-artifact-identity.ps1')
        + "; Get-CompilerEvidenceHash -RepositoryRoot " + quote(ROOT)
        + " -LiteralPath " + quote(path) + " -ArchivedNativeBuild | ConvertTo-Json -Compress")
    result = subprocess.run(['pwsh', '-NoProfile', '-Command', script], cwd=ROOT,
                            capture_output=True, text=True, encoding='utf-8', check=True, timeout=30)
    identity = json.loads(result.stdout)
    assert identity['IdentitySource'] == 'recorded-native-build'
    return identity['Hash']


def validate_result_build(runtime_path: Path, runtime_hash: str, build_path: Path) -> None:
    """Check all paired pins, including the build-only check inherited by a closed Result run."""
    from phase_compiler_preflight import CompilerPreflight
    from phase_replay_coverage import ReplayCoverage
    from source_phase_context import authority
    from verification_focused_proof import closed_processes
    from verification_observations import read, require
    from verification_source_proof import current_build_inputs

    require(runtime_path.is_relative_to(ROOT) and build_path.is_relative_to(ROOT)
            and sha(runtime_path) == runtime_hash, 'RESULT_RUNTIME_IDENTITY')
    proof, birth = read(runtime_path), read(build_path)
    pins = proof['inputHashes']
    name = ROOT / authority.COMPILER_PREFLIGHT
    if str(name) not in pins or pins[str(name)] == sha(name):
        current_build_inputs(ROOT, birth)
        require(all(sha(Path(key)) == digest for key, digest in pins.items()), 'RESULT_CURRENT_INPUT')
        return
    registry = read(ROOT / 'scripts/contracts/structural-parity-detail.json')
    phase, = (item for item in registry['phaseProgress'] if item['phase'] == 'llvm-generation')
    paired = read(ROOT / phase['decisionInventory']['pairedRecord'])
    contract = paired['executionInputs']['contract']
    reader = ReplayCoverage(ROOT, contract['path'])
    require(reader.reference(reader.path) == contract and reader.phase == 'llvm-generation'
            and reader.contract['preflightReader'] == reader.reference('scripts/phase_compiler_preflight.py'),
            'RESULT_PHASE_PREFLIGHT')
    sweep = reader.linked(reader.contract['windows'])
    guard = CompilerPreflight(reader, reader.contract['compilerPreflight'], sweep['build'], sweep['native'])
    guard.build_inputs(ROOT, birth)
    require(reader.reference(build_path) == sweep['build'] and reader.hashes.hash(runtime_path) == runtime_hash
            and proof['mode'] == 'paired' and proof['status'] == 'passed'
            and proof['inputsStable'] is True and proof['processesStopped'] is True
            and proof['completed'] == proof['total'] == 12
            and all(pins.get(str(reader.local(sweep[key]['path']))) == sweep[key]['sha256']
                    for key in ('build', 'native'))
            and pins.get(str(guard.current)) == guard.previous, 'RESULT_BUILD_PREFLIGHT')
    processes = closed_processes(proof, runtime_path, reader.hashes)
    compiler = reader.local(sweep['native']['path'])
    commands = [p['command'] for p in processes.values()]
    require(sum(Path(cmd[0]) == compiler and cmd[1:2] == ['build'] for cmd in commands) == 12
            and all(guard.current.name.casefold() not in ' '.join(cmd).casefold() for cmd in commands),
            'RESULT_EXECUTED_PREFLIGHT')
    require(all(reader.hashes.hash(guard.resolve(key, digest)) == digest for key, digest in pins.items()),
            'RESULT_PAIRED_INPUT')
    reader.hashes.finish()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--contract", type=Path)
    mode.add_argument("--result-build", nargs=3, metavar=('RUNTIME', 'SHA256', 'BUILD'))
    args = parser.parse_args()
    if args.result_build:
        path, digest, build = args.result_build
        validate_result_build(Path(path).resolve(), digest, Path(build).resolve())
    else:
        validate_sources([], contract_path=args.contract.resolve())
