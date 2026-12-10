"""Verify the approved borrowed-enum match subject structure for one original fixture."""

import argparse
from dataclasses import dataclass, replace
import re
from pathlib import Path
from textwrap import dedent

from verification_focused_proof import closed_processes
from verification_json_records import write_json_atomic
from verification_observations import InputSnapshot, read, require


ROOT = Path(__file__).resolve().parent.parent
PHASES = (
    "typed-ir-nodes-phase0",
    "typed-ir-nodes-phase1",
    "typed-ir-nodes-phase2",
    "typed-ir-nodes",
)
DECISION = "expression-lowering.canonical-borrowed-enum-payload"
FIXTURES = ("metadata.slg", "keys.slg")
AST = re.compile(r"ast source (\d+) node (\d+) kind (\d+) parent -?\d+ start (\d+) length (\d+) .+")
IR = re.compile(
    r"node (\d+) kind (\d+) parent -?\d+ source (\d+) ast (-?\d+) symbol (-?\d+)"
    r" target (-?\d+) type (-?\d+(?:/-?\d+){5}) payload -?\d+ opcode -?\d+"
    r" operands (-?\d+)/(-?\d+)/(-?\d+) flags \d+"
)


@dataclass(frozen=True)
class Node:
    kind: int
    source: int
    ast: int
    symbol: int
    target: int
    type: str
    operands: tuple[int, int, int]


def check(condition, message):
    require(condition, "BORROWED_ENUM_" + message)


def parse_ast(text):
    nodes = {}
    for line in text.splitlines():
        match = AST.fullmatch(line)
        check(match is not None, "AST_RECORD")
        source, index, kind, start, length = map(int, match.groups())
        check((source, index) not in nodes, "DUPLICATE_AST_NODE")
        nodes[source, index] = (kind, start, length)
    return nodes


def parse_ir(text):
    nodes = {}
    for line in text.splitlines():
        match = IR.fullmatch(line)
        check(match is not None, "IR_RECORD")
        index, kind, source, ast, symbol, target = map(int, match.groups()[:6])
        check(index not in nodes, "DUPLICATE_IR_NODE")
        nodes[index] = Node(kind, source, ast, symbol, target, match[7], tuple(map(int, match.groups()[7:])))
    return nodes


def structure(ast, ir, files):
    def span(node):
        position = (node.source, node.ast)
        check(position in ast and node.source < len(files), "SOURCE_SPAN")
        kind, start, length = ast[position]
        content = files[node.source]
        check(length > 0 and start + length <= len(content), "SOURCE_BOUNDS")
        return (FIXTURES[node.source], start, length, kind, content[start:start + length].decode("utf-8"))

    def at(index):
        check(index in ir, "MISSING_OPERAND")
        return ir[index]

    def binding(node):
        check(node.kind == 5 and node.symbol >= 0, "READ_BINDING")
        if node.operands[0] >= 0:
            declaration = at(node.operands[0])
            check(declaration.kind == 17 and declaration.symbol == node.symbol
                  and declaration.source == node.source, "LOCAL_BINDING_EDGE")
        else:
            declarations = [n for n in ir.values()
                            if n.kind == 10 and (n.source, n.symbol) == (node.source, node.symbol)]
            check(len(declarations) == 1, "PARAMETER_DECLARATION")
            declaration = declarations[0]
        check(node.type.partition("/")[0] == declaration.type.partition("/")[0], "BINDING_TYPE")
        return (span(node), node.type, declaration.kind, span(declaration), declaration.type)

    results = {}
    for node in ir.values():
        if node.kind != 27:
            continue
        match_span = span(node)
        check(match_span not in results, "DUPLICATE_MATCH")
        subject = at(node.operands[0])
        if subject.kind == 5:
            subject_structure = ("read", binding(subject))
        else:
            check(subject.kind == 6 and subject.symbol >= 0, "MATCH_SUBJECT_KIND")
            declarations = [n for n in ir.values()
                            if n.kind == 0 and (n.source, n.symbol) == (subject.target, subject.symbol)]
            check(len(declarations) == 1, "SELECTED_CALLEE")
            callee = declarations[0]
            check(subject.type.partition("/")[0] == callee.type.partition("/")[0], "CALL_RESULT_TYPE")
            subject_structure = ("call", span(subject), subject.type, span(callee), callee.type,
                                 binding(at(subject.operands[0])))
        results[match_span] = subject_structure
    check(len(results) == 3, "FIXTURE_MATCH_COUNT")
    return results


def same_structure(reference, candidate):
    check(reference.keys() == candidate.keys(), "MATCH_SOURCE_CHANGED")
    check(reference == candidate, "SUBJECT_STRUCTURE_CHANGED")


def verify(observations_path, failure_path, output):
    hashes = InputSnapshot()

    def local(path):
        file = (ROOT / path).resolve()
        check(file.is_relative_to(ROOT), "PATH_BOUNDARY")
        return file

    def ref(path):
        file = local(path)
        return {"path": file.relative_to(ROOT).as_posix(), "sha256": hashes.hash(file)}

    def linked(reference):
        file = local(reference["path"])
        check(hashes.hash(file) == reference["sha256"], "REFERENCE_CHANGED")
        return file

    def closed(record, path, count):
        check(record["status"] == "passed" and record["completed"] == record["total"] == count
              and record["inputsStable"] and record["processesStopped"], "EXECUTION_INCOMPLETE")
        return closed_processes(record, path, hashes)

    observations_path, failure_path = local(observations_path), local(failure_path)
    observation_ref, failure_ref = ref(observations_path), ref(failure_path)
    observations, failure = read(observations_path), read(failure_path)
    processes = closed(observations, observations_path, len(PHASES))
    check(len(processes) == 8 and observations["originalExactIndexOutputPass"] is False,
          "FOUR_PHASE_INVENTORY")
    check(failure["originalExactOutputPassed"] is False and failure["semanticIdentityChecksPassed"] == 4,
          "ORIGINAL_RESULT_NOT_PRESERVED")
    original_text, failed_text = (linked(failure[k]) for k in ("priorObserverOutput", "currentObserverOutput"))
    producer_path = linked(failure["verification"])
    producer = read(producer_path)
    check(producer["status"] == "failed" and producer["completed"] == 0 and producer["total"] == 4
          and producer["inputsStable"] and producer["processesStopped"]
          and producer["expectedOutputSha256"] == hashes.hash(original_text),
          "ORIGINAL_OBSERVER_EXECUTION")
    original_processes = closed_processes(producer, producer_path, hashes)
    check(len(original_processes) == 4 and all(p["exit"] == 0 for p in original_processes.values())
          and str(failed_text) in original_processes, "ORIGINAL_OBSERVER_PROCESS")
    check(original_text.read_bytes() != failed_text.read_bytes(), "ORIGINAL_MISMATCH_NOT_PRESERVED")
    for file in (original_text, failed_text):
        lines = file.read_text(encoding="utf-8-sig").splitlines()
        check([line for line in lines if "IDENTITY " in line]
              == [f"PHASE {phase} IDENTITY passed=true" for phase in range(4)], "ORIGINAL_IDENTITY_CHECK")
        check(len([line for line in lines if line.startswith("MATCH ")]) == 12, "ORIGINAL_MATCH_INVENTORY")

    for path, expected in observations["inputHashes"].items():
        check(hashes.hash(local(path)) == expected, "OBSERVATION_INPUT_CHANGED")
    fixture_dir = next(
        local(path).parent for path in observations["inputHashes"] if local(path).name == FIXTURES[0]
    )
    diagnostic_path = fixture_dir / "result.json"
    check(str(diagnostic_path) in observations["inputHashes"], "FIXTURE_EXECUTION_NOT_PINNED")
    fixture_record = read(diagnostic_path)
    fixture_processes = closed(fixture_record, diagnostic_path, 4)
    paths = tuple(fixture_dir / name for name in FIXTURES)
    files = tuple(p.read_bytes() for p in paths)
    observer = original_text.parent / "phase-identity-original.slg"
    observer_ref = ref(observer)
    excerpts = {name: dedent(body).encode("utf-8") for body, name in
                re.findall(r'"""\n(.*?)\n    """ => (source\d+)', observer.read_text(encoding="utf-8"), re.S)}
    check(tuple(excerpts.get(name) for name in ("source1132", "source2018")) == files, "FIXTURE_SOURCE_CHANGED")
    check(all(fixture_record["inputHashes"][str(p)] == hashes.hash(p) for p in paths), "FIXTURE_INPUT_CHANGED")

    capture_paths = observations["allCaptureHashes"]
    nodes = {}
    for side in ("historical", "current"):
        check(set(capture_paths[side]) == {"ast-nodes", *PHASES}, "CAPTURE_INVENTORY")
        for mode, reference in capture_paths[side].items():
            file = linked(reference)
            available = {**fixture_processes, **processes}
            check(str(file) in available, "CAPTURE_PROCESS")
            process = available[str(file)]
            command = process["command"]
            check(command[1] == mode and list(map(local, command[2:])) == list(paths)
                  and process["exit"] == 0 and not Path(process["stderrPath"]).read_bytes()
                  and str(local(command[0])) in observations["inputHashes"], "CAPTURE_COMMAND")
            expected_compiler = next(local(path) for path in observations["inputHashes"] if
                                     local(path).name == "compiler.exe" and
                                     local(path).parent.name == ("native-qualified" if side == "historical" else "native"))
            check(local(command[0]) == expected_compiler, "CAPTURE_COMPILER")
            content = file.read_text(encoding="utf-8-sig")
            nodes[side, mode] = parse_ast(content) if mode == "ast-nodes" else parse_ir(content)

    rows = []
    for phase, mode in enumerate(PHASES):
        before = structure(nodes["historical", "ast-nodes"], nodes["historical", mode], files)
        after = structure(nodes["current", "ast-nodes"], nodes["current", mode], files)
        same_structure(before, after)
        rows.append({"id": f"phase-{phase}", "status": "passed", "subjectStructures": [
            {"match": place, "subject": after[place]} for place in sorted(after)
        ]})

    current_ast, current_ir = nodes["current", "ast-nodes"], nodes["current", PHASES[-1]]
    expected = structure(current_ast, current_ir, files)
    matches = [(key, node) for key, node in current_ir.items() if node.kind == 27]
    match_id, match = matches[0]
    subject = current_ir[match.operands[0]]
    parameter_id, parameter = next(
        (key, node) for key, node in current_ir.items()
        if node.kind == 10 and (node.source, node.symbol) == (subject.source, subject.symbol)
    )
    different_parameter = next(node for node in current_ir.values()
                               if node.kind == 10 and node.source == parameter.source
                               and node.ast != parameter.ast)
    edits = (
        ("changed-subject-type", match.operands[0], replace(subject, type="0/0/0/0/0/0")),
        ("different-declaration", parameter_id, replace(parameter, ast=different_parameter.ast)),
        ("wrong-match-operand", match_id, replace(match, operands=(matches[1][1].operands[0], *match.operands[1:]))),
    )
    controls = []
    for name, index, changed in edits:
        try:
            same_structure(expected, structure(current_ast, current_ir | {index: changed}, files))
        except ValueError:
            controls.append(name)
        else:
            raise ValueError("BORROWED_ENUM_NEGATIVE_CONTROL_ACCEPTED: " + name)
    source, start, _, _, text = next(iter(expected))
    index = FIXTURES.index(source)
    changed_source = list(files)
    changed_source[index] = files[index][:start] + b"!" + files[index][start + 1:]
    check(text.startswith("source") or "when" in text, "FIXTURE_CONTROL_RANGE")
    try:
        same_structure(expected, structure(current_ast, current_ir, tuple(changed_source)))
    except ValueError:
        controls.append("changed-source-bytes")
    else:
        raise ValueError("BORROWED_ENUM_NEGATIVE_CONTROL_ACCEPTED: changed-source-bytes")

    result = {
        "schemaVersion": 1, "status": "passed", "decisionId": DECISION,
        "scope": "User-approved structural comparison for the original borrowed-enum fixture only",
        "completed": 4, "total": 4, "cases": rows, "negativeControlsRejected": controls,
        "verifier": ref(Path(__file__)), "rawObservations": observation_ref, "originalFailure": failure_ref,
        "originalObserver": observer_ref, "originalOutput": ref(original_text),
        "observedFailedOutput": ref(failed_text), "fixtureInputs": [ref(p) for p in paths],
        "originalExactOutputPassed": False, "inputsStable": True, "processesStopped": True,
        "newCompilerInvocations": 0, "phaseCompletionCredit": 0, "claimsGoalComplete": False,
    }
    hashes.finish()
    write_json_atomic(local(output), result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--original-failure", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    verify(args.observations, args.original_failure, args.output)
