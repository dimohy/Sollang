"""Require a native compiler product to match its canonical source inputs."""

import hashlib
import json
from pathlib import Path


def _historical_controller(root, record, pins, sources, stdlib, reference):
    """Admit one explicitly preserved verifier version, never a compiler input."""
    failure = "PAIRED_COMPILER_HISTORICAL_CONTROLLER_INVALID"
    controller = root / "scripts/verify-c385-preir-call-numeric.py"
    if (not isinstance(reference, dict) or set(reference) not in (
                {"path", "sha256"}, {"path", "sha256", "dependencies"})
            or not isinstance(reference["path"], str) or not isinstance(reference["sha256"], str)
            or str(controller) not in pins):
        raise ValueError(failure)
    snapshot = (root / reference["path"]).resolve()
    if (not snapshot.is_relative_to((root / "artifacts/verification").resolve())
            or not snapshot.is_file() or snapshot == controller.resolve()
            or hashlib.sha256(snapshot.read_bytes()).hexdigest().upper()
                != reference["sha256"].upper()
            or reference["sha256"].upper() != pins[str(controller)].upper()):
        raise ValueError(failure)
    emission, link = record.get("emission", {}), record.get("link", {})
    processes = record.get("processes", [])
    if (emission.get("status") != "passed" or emission.get("mode") != "emit"
            or link.get("status") != "passed" or link.get("mode") != "link"
            or not isinstance(processes, list) or len(processes) != 3 or any(
                not isinstance(p, dict) or type(p.get("exit")) is not int
                or p.get("exit") != 0 or p.get("shutdownConfirmed") is not True
                or p.get("naturalShutdownObservation", {}).get("outcome") != "drained"
                for p in processes)):
        raise ValueError(failure)
    commands = [p.get("command", []) for p in processes]
    if any(not isinstance(command, list) or not all(isinstance(arg, str) for arg in command)
           for command in commands):
        raise ValueError(failure)
    emit, assemble, linked = commands
    if (len(emit) != 7 or emit[2] != "emit" or len(linked) != 11 or linked[2] != "link"
            or len(assemble) != 4 or Path(assemble[0]).name not in ("llvm-as", "llvm-as.exe")
            or assemble[1] != emit[6] or linked[6] != emit[6]
            or linked[1] != emit[1] or linked[3:5] != emit[3:5]
            or any(str(controller) in command for command in commands)):
        raise ValueError(failure)
    specification = Path(emit[5])
    if (str(specification) not in pins or not specification.is_file()
            or hashlib.sha256(specification.read_bytes()).hexdigest().upper()
                != pins[str(specification)].upper()):
        raise ValueError(failure)
    declared = json.loads(specification.read_bytes())
    expected_sources = [str(path) for path in sources]
    required = {str(path) for path in [*sources, *stdlib]}
    declared_pins = declared.get("inputHashes", {})
    if (declared.get("schemaVersion") != 1 or declared.get("sourcePaths") != expected_sources
            or not isinstance(declared_pins, dict) or set(declared_pins) != required
            or any(not isinstance(value, str) for value in declared_pins.values())
            or any(str(controller) == name for name in declared_pins)
            or any(declared_pins[name].upper() != pins[name].upper() for name in required)
            or emission.get("sourceCount") != len(sources)
            or emission.get("declaredInputCount") != len(required)
            or emission.get("compilerAssemblySha256") != emit[4]
            or link.get("compilerAssemblySha256") != emit[4]
            or pins.get(emit[3], "").upper() != emit[4].upper()):
        raise ValueError(failure)
    versions = {controller: snapshot}
    dependencies = reference.get('dependencies', [])
    if not isinstance(dependencies, list):
        raise ValueError(failure)
    for dependency in dependencies:
        if (not isinstance(dependency, dict) or set(dependency) != {'source', 'path', 'sha256'}
                or dependency['source'] != 'scripts/verification_async_workers.py'
                or not isinstance(dependency['path'], str)
                or not isinstance(dependency['sha256'], str)):
            raise ValueError(failure)
        source = root / dependency['source']
        preserved = (root / dependency['path']).resolve()
        if (source in versions or str(source) not in pins
                or not preserved.is_relative_to((root / 'artifacts/verification').resolve())
                or not preserved.is_file() or preserved == source.resolve()
                or hashlib.sha256(preserved.read_bytes()).hexdigest().upper()
                    != dependency['sha256'].upper()
                or dependency['sha256'].upper() != pins[str(source)].upper()
                or str(source) in declared_pins
                or any(str(source) in command for command in commands)):
            raise ValueError(failure)
        versions[source] = preserved
    return versions


def current_build_inputs(root: Path, record: dict, *, historical_controller=None) -> list[Path]:
    pins = record.get("inputHashesStart")
    if (record.get("status") != "passed" or record.get("inputsStable") is not True
            or not isinstance(pins, dict) or not pins or pins != record.get("inputHashesEnd")
            or not record.get("inputFingerprint")
            or record["inputFingerprint"] != record.get("finalInputFingerprint")):
        raise ValueError("PAIRED_COMPILER_SOURCE_PROOF_INCOMPLETE")
    manifest = root / "tests/Sollang.ExampleTests/Fixtures/selfhost-sollangc-driver.sources.txt"
    if str(manifest) not in pins or not manifest.is_file():
        raise ValueError("PAIRED_COMPILER_CANONICAL_MANIFEST_MISSING")
    sources = [root / line.strip() for line in manifest.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    stdlib = list((root / "stdlib").rglob("*.slg"))
    if not sources or not stdlib or any(str(path) not in pins for path in [*sources, *stdlib]):
        raise ValueError("PAIRED_COMPILER_SOURCE_CLOSURE_INCOMPLETE")
    versions = {} if historical_controller is None else _historical_controller(
        root, record, pins, sources, stdlib, historical_controller)
    archived_tools = []
    for name, expected in pins.items():
        path = Path(name)
        if path in versions:
            if not path.is_file():
                raise ValueError("PAIRED_COMPILER_SOURCE_INPUT_DRIFT: " + name)
            continue
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest().upper() != expected.upper():
            from completed_artifact_plan import sealed_verification_tool
            archived = sealed_verification_tool(root, path, expected)
            if archived is None:
                raise ValueError("PAIRED_COMPILER_SOURCE_INPUT_DRIFT: " + name)
            archived_tools.append(archived)
    return [Path(__file__).resolve(), *[Path(name) for name in pins], *versions.values(), *archived_tools]
