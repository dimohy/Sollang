"""Prepares the evidence of a library unit or of a compiler defect from results that other scripts have recorded.

usage: python scripts/prepare-unit-record.py library NAME --root DIR --texts FILE --suites PATTERN... --records FILE... [--sources PATH...] [--ledger FILE]
       python scripts/prepare-unit-record.py defect ID --root DIR --entries FILE --baseline FILE --candidate FILE

DIR gets scripts/contracts/evidence/current-NAME-DATE.json or scripts/contracts/evidence/ID/. Name a new folder below
artifacts for a draft and the repository for the final files. Nothing here runs a program or changes a ledger.

library  reads the records of scripts/run-network-suites.py. Each suite is one step for each compiler and target, m for
         C# and n for SLG. The unit has passed when both compilers passed every suite on Windows and Linux with the files
         that are here now. FILE of --texts holds title, scope, contract, limits, corrections, focus, next and the labels
         implementation, paired and controls. --ledger writes the pieces for active-goal-progress.json.
defect   reads the entry ID of --entries, which names its cases, its compilers and its fixture, and two results of the
         case runner, a JSON file with compilers and defects. The compilers of the entry have to be wrong in the
         baseline, and both compilers right in the candidate. scripts/preserve-compiler-defect-shaping-evidence.ps1
         writes the files.

Exit code: 0 written, 1 written but not passed, 2 refused.
"""
import argparse, datetime, fnmatch, hashlib, json, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SIDES, TARGETS = {"C#": "m", "SLG": "n"}, ("windows", "linux", "linux-asan")
EVIDENCE = pathlib.PurePosixPath("scripts/contracts/evidence")


def refuse(text):
    sys.stderr.write(f"prepare-unit-record: {text}\n")
    sys.exit(2)


def read(path):
    return json.loads(pathlib.Path(path).read_text("utf-8"))


def digest(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest().upper()


def named(path):
    path = pathlib.Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()


def pin(path):
    return {"path": named(path), "sha256": digest(path)}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8", newline="\n")
    print("written", path)


def library():
    texts, steps, problems, skipped, times, compilers, peers, files = read(options.texts), [], [], [], {}, {}, {}, {}
    records, wanted, observed = {}, {(kind, target) for kind in SIDES for target in ("windows", "linux")}, []
    for path in options.records:
        record = read(path)
        side = record["compiler"]["kind"], record["target"]
        if side in records:
            refuse(f"two records for {side[0]} on {side[1]}")
        records[side] = record
    names = sorted({name for record in records.values() for name in record["suites"]
                    if any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(name.split("/")[0], p) for p in options.suites)})
    names = [name for name in names if " --only " not in name]
    if not names:
        refuse("no record has one of the suites")
    for kind, target in sorted(wanted | set(records), key=lambda side: (TARGETS.index(side[1]), SIDES[side[0]])):
        prefix, suites = f"{SIDES[kind]}-{target}", records.get((kind, target), {"suites": {}})["suites"]
        times[prefix] = {"cases": 0, "caseSeconds": 0.0}
        for name in names:
            step, suite = f"{prefix}-{name.replace('/', '-')}", suites.get(name)
            last = suite["attempts"][-1] if suite else None
            if last is None:
                state = "not-run"
            elif stale := [path for path, sha in suite["inputs"].items() if not (ROOT / path).is_file() or digest(ROOT / path).lower() != sha.lower()]:
                state = "outdated"
                problems += [f"{step}: {path} has changed since" for path in stale[:3]]
            elif last["state"] == "passed" and all(item["state"] == "passed" for item in suite["attempts"]):
                state = "complete"
            else:
                state = "unreliable" if last["state"] == "passed" else "failed"
            steps.append({"id": step, "status": state})
            if state != "complete":
                problems.append(f"{step}: {state}")
            if last is None:
                continue
            seen = compilers.setdefault(kind, suite["compiler"])
            if seen["sha256"] != suite["compiler"]["sha256"]:
                refuse(f"{step} comes from another {kind} compiler than the suites before it")
            times[prefix]["cases"] += last["passed"] + len(last["failed"])
            times[prefix]["caseSeconds"] = round(times[prefix]["caseSeconds"] + last.get("seconds", 0), 1)
            observed += [last["at"]] if "at" in last else []
            files |= suite["inputs"]
            skipped += [{"id": f"{step}: {case.partition(': ')[0]}", "reason": case.partition(": ")[2] or "skipped by its suite"} for case in last["skipped"]]
            peers |= {f"{target}: {peer}": version for peer, version in suite.get("peers", {}).items() if version}
    complete = sum(step["status"] == "complete" for step in steps)
    latest = max(map(datetime.datetime.fromisoformat, observed)).astimezone(datetime.timezone.utc)
    evidence = (EVIDENCE / f"current-{options.name}-{latest:%Y-%m-%d}.json").as_posix()
    compiler = lambda kind: {"path": named(pathlib.Path(compilers[kind]["path"]).with_suffix(".dll" if kind == "C#" else ".exe")),
                             "sha256": compilers[kind]["sha256"].upper()} if kind in compilers else None
    status = "passed" if complete == len(steps) else "incomplete"
    write(options.root / evidence, {
        "schemaVersion": 1, "status": status, "observedAtUtc": latest.isoformat(),
        "base": subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
        "sources": [pin(ROOT / path) for path in sorted(options.sources)], "steps": steps, "completed": complete, "total": len(steps), "passed": complete,
        "scope": texts["scope"], "additionalSweepPermitted": False, "claimsDefectPromotion": False, "managed": compiler("C#"), "native": compiler("SLG"),
        "contract": texts["contract"], "limits": texts["limits"], "corrections": texts["corrections"],
        "inputs": {path: files[path].upper() for path in sorted(files)}, "results": [pin(path) for path in options.records], "caseTimes": times,
        "comparison": {"peers": dict(sorted(peers.items())), "totals": {"checks": sum(item["cases"] for item in times.values()), "skipped": len(skipped)}},
        "regression": [], "notApplicable": skipped, "contractInputs": [pin(ROOT / path) for path in sorted(options.sources) if path.startswith("scripts/contracts/")]})
    if options.ledger:
        labelled = [{"id": part, "label": texts[part], "status": "complete" if complete == len(steps) else "in-progress", "evidence": evidence}
                    for part in ("implementation", "paired", "controls")]
        done = "complete" if complete == len(steps) else "in-progress"
        write(options.ledger, {
            "currentFocusedGate": texts["title"],
            "currentWork": {"id": options.name, "title": texts["title"], "status": done, "focus": texts["focus"], "next": texts["next"], "steps": labelled,
                            "focusedCases": [step | {"evidence": evidence} for step in steps]},
            "focusedGates[0]": {"name": texts["title"], "status": done, "completed": complete, "total": len(steps), "evidence": evidence},
            "workspaceContinuation20261207": {"current" + "".join(word.capitalize() for word in options.name.split("-")): {
                "status": status, "evidence": {"path": evidence, "sha256": digest(options.root / evidence)}, "focusedPassed": complete, "focusedTotal": len(steps), "nextStep": texts["next"]}}})
    print(f"{complete} of {len(steps)} steps are complete, {len(skipped)} cases were skipped", *problems, sep="\n")
    return 0 if status == "passed" else 1


def observation(result, cases, kinds):
    """The lines of the cases, and the number of wrong programs of each compiler in each case."""
    lines = [f"{SIDES[kind]} {result['compilers'][key]['path']} sha256 {result['compilers'][key]['sha256'].upper()}" for kind, key in kinds.items()]
    wrong = {}
    present = {case["id"]: case for case in result["defects"]}
    if missing := [case for case in cases if case not in present]:
        refuse(f"{result['tag']} has no result for {', '.join(missing)}")
    for case in cases:
        for program, sides in present[case]["programs"].items():
            for kind, key in kinds.items():
                if key not in sides:
                    refuse(f"{result['tag']} has no result of {kind} for {case}")
                for run in sides[key]:
                    lines.append(f"{case} {program} {kind}: {run['state']} {run['seen']}".rstrip())
                    wrong[case, kind] = wrong.get((case, kind), 0) + (run["state"] != "ok")
    return "\n".join(lines), wrong


def defect():
    entry = next((entry for entry in read(options.entries)["entries"] if entry["id"] == options.name), None) or refuse(f"{options.entries} has no entry {options.name}")
    kinds, before, after = {"C#": "cs", "SLG": "slg"}, read(options.baseline), read(options.candidate)
    if not entry.get("focusedFixture") or not (ROOT / entry["focusedFixture"]).is_file():
        refuse(f"the focused fixture of {options.name} is not in the repository: {entry.get('focusedFixture')}")
    seen, wrong = observation(before, entry["cases"], kinds)
    if silent := [f"{kind} in {case}" for case, affected in entry["cases"].items() for kind in affected if not wrong[case, kind]]:
        refuse(f"the baseline does not show the defect of {', '.join(silent)}")
    found, still = observation(after, entry["cases"], kinds)
    if left := [f"{kind} in {case}" for (case, kind), count in still.items() if count]:
        refuse(f"the candidate is not right: {', '.join(left)}")
    command = lambda result: f"python -X utf8 -B {options.runner} {result['compilers']['cs']['path']} {result['compilers']['slg']['path']} {' '.join(entry['cases'])}"
    evaluator = ROOT.parent / "AgenticShaping/evals"
    copied = options.root.parent / "AgenticShaping/evals"
    if copied != evaluator:  # The script looks for the evaluator beside the repository.
        if copied.parent.exists():
            refuse(f"{copied.parent} is there already, and a draft may only remove its own copy")
        shutil.copytree(evaluator, copied, ignore=lambda folder, names: [name for name in names if not name.endswith(".mjs")])
    try:
        words = {"DefectId": entry["id"], "InputFingerprint": digest(ROOT / entry["focusedFixture"]), "BaselineCommand": command(before), "BaselineObservation": seen,
                 "BaselineProvenance": f"{named(options.baseline)} sha256 {digest(options.baseline)}", "CandidateCommand": command(after), "CandidateObservation": found,
                 "CandidateProvenance": f"{named(options.candidate)} sha256 {digest(options.candidate)}", "Reason": entry["rootCause"], "AssetKind": "fixture",
                 "AuthorityPath": entry["focusedFixture"], "SourceEvidence": (EVIDENCE / entry["id"] / "baseline.output.txt").as_posix(),
                 "ValidatorEvidence": (EVIDENCE / entry["id"] / "candidate.output.txt").as_posix(), "ConsumerEvidence": entry["focusedFixture"], "RepositoryRoot": options.root}
        done = subprocess.run(["pwsh", "-NoProfile", "-File", ROOT / "scripts/preserve-compiler-defect-shaping-evidence.ps1",
                               *(str(part) for name, value in words.items() for part in (f"-{name}", value))], capture_output=True, text=True, encoding="utf-8")
    finally:
        if copied != evaluator:
            shutil.rmtree(copied.parent)
    if done.returncode != 0:
        refuse(done.stderr.strip() or done.stdout.strip())
    print(done.stdout.strip())
    folder = (EVIDENCE / entry["id"]).as_posix()
    write(options.root / f"{entry['id']}.ledger-entry.json", {
        "id": entry["id"], "classification": entry["classification"], "state": "candidate-fixed", "owner": entry["title"], "rootCause": entry["rootCause"],
        "focusedFixture": entry["focusedFixture"], "baselineEvidence": f"{folder}/baseline.output.txt", "sourceComparisonComplete": True, "implementationStarted": True,
        "closureGate": entry["closureGate"], "shapingEvidence": {"inputFingerprint": words["InputFingerprint"], "baselineReceipt": f"{folder}/baseline.json",
                                                               "tracePath": f"{folder}/as-us-001.json", "candidateReceipt": f"{folder}/candidate.json"}})
    return 0


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
kinds = parser.add_subparsers(required=True)
for function, help_text in ((library, "a unit of the standard library"), (defect, "a compiler defect")):
    part = kinds.add_parser(function.__name__, help=help_text)
    part.set_defaults(function=function)
    part.add_argument("name")
    part.add_argument("--root", type=pathlib.Path, required=True)
    if function is library:
        part.add_argument("--texts", type=pathlib.Path, required=True)
        part.add_argument("--suites", nargs="+", required=True)
        part.add_argument("--records", nargs="+", type=pathlib.Path, required=True)
        part.add_argument("--sources", nargs="*", default=[], help="files of the unit, relative to the repository")
        part.add_argument("--ledger", type=pathlib.Path)
    else:
        for option in ("--entries", "--baseline", "--candidate"):
            part.add_argument(option, type=pathlib.Path, required=True)
        part.add_argument("--runner", default="artifacts/active/http/session/triage/run.py", help="the case runner that wrote the two results")
options = parser.parse_args()
options.root = options.root.resolve()
if options.root != ROOT and not options.root.is_relative_to(ROOT / "artifacts"):
    refuse("--root is the repository or a folder below its artifacts")
sys.exit(options.function())
