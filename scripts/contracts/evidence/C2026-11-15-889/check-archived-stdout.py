import argparse
import hashlib
import json
from pathlib import Path


def read_observed(path, expected_hash):
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest().upper() != expected_hash:
        raise ValueError(f"archived output changed: {path}")
    return content


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("record", type=Path)
    args = parser.parse_args()
    record = json.loads(args.record.read_text(encoding="utf-8-sig"))
    case, = (row for row in record["cases"] if row["id"] == "generic-declaration")
    process, = (
        row for row in record["processes"]
        if len(row["command"]) == 1 and Path(row["command"][0]).parent.name == "failure-generic-declaration"
    )
    if not record["inputsStable"] or not record["processesStopped"] or not process["shutdownConfirmed"]:
        raise ValueError("the recorded run did not close with stable inputs")
    stdout = read_observed(Path(process["stdoutPath"]), process["stdoutSha256"])
    stderr = read_observed(Path(process["stderrPath"]), process["stderrSha256"])
    diagnostic = case["sourceBinding"]["diagnostic"]
    if process["exit"] != 3221225501 or case["runExit"] != process["exit"] or stderr != diagnostic.encode():
        raise ValueError("the allocation failure did not produce the expected diagnostic and exit")
    print(json.dumps({"stdout": stdout.decode(), "stderr": diagnostic, "originalExit": process["exit"]}))
    return 1 if stdout else 0


if __name__ == "__main__":
    raise SystemExit(main())
