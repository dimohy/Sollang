import argparse
import hashlib
import json
from pathlib import Path


def sha(content):
    return hashlib.sha256(content).hexdigest().upper()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("record", type=Path)
    parser.add_argument("log", type=Path)
    parser.add_argument("case")
    parser.add_argument("expected_message")
    args = parser.parse_args()

    record = json.loads(args.record.read_text(encoding="utf-8-sig"))
    case, = (row for row in record["cases"] if row["id"] == args.case)
    process, = (
        row for row in record["processes"]
        if row.get("stdoutPath") and Path(row["stdoutPath"]).parent.name == args.case
        and Path(row["stdoutPath"]).name == "build.stdout"
    )
    if not (record["inputsStable"] and record["processesStopped"] and process["shutdownConfirmed"]):
        raise ValueError("the archived observation did not close with stable inputs")
    output = args.log.read_bytes()
    diagnostic = output.decode("utf-8-sig").replace("\r\n", "\n").rstrip()
    if sha(output) != process["stderrSha256"] or diagnostic != case["buildStderr"]:
        raise ValueError("the archived stderr does not match the original process and case")
    if not case["passed"] or case["expectedBuildExit"] != 1 or case["buildExit"] != 1 or process["exit"] != 1:
        raise ValueError("the compiler did not return the intended diagnostic exit")
    if not case["rejectedBeforeLlvm"] or case["unexpectedLlvmOutputs"]:
        raise ValueError("the diagnostic was not observed before code generation")
    if args.expected_message not in diagnostic:
        raise ValueError("the compiler emitted a different diagnostic")
    print(json.dumps({"case": args.case, "compilerExit": process["exit"], "llvmOutputCount": 0, "diagnostic": diagnostic}))


if __name__ == "__main__":
    main()
