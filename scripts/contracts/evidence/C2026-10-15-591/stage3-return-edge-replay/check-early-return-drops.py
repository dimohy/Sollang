import argparse
import json
import re
from pathlib import Path


def function_body(module, symbol):
    pattern = rf"^define [^\n]*@{re.escape(symbol)}\([^\n]*\) \{{\n(.*?)^\}}"
    match = re.search(pattern, module, re.MULTILINE | re.DOTALL)
    if match is None:
        raise ValueError(f"missing function {symbol}")
    return match.group(1)


def check_resource(module, resources):
    observations = []
    for source, symbol, acquisition, release_count in resources:
        body = function_body(module, symbol)
        if f"@{acquisition}(" not in body:
            raise ValueError(f"{source} does not call the matching resource producer")
        labels = list(re.finditer(r"^([A-Za-z0-9._]+):[^\n]*\n", body, re.MULTILINE))
        blocks = {
            label.group(1): body[label.end():labels[index + 1].start() if index + 1 < len(labels) else len(body)]
            for index, label in enumerate(labels)
        }
        owners = [
            (label, match.group("value"), match.group("type"))
            for label, block in blocks.items()
            for match in re.finditer(
                r"(?m)^  (?P<value>%\w+) = load (?P<type>%sollang\.(?:source_text|struct\.\w+)), ptr %\w+_arm1_payload,",
                block,
            )
        ]
        if len(owners) != 1:
            raise ValueError(f"{source} must have exactly one owned pattern binding")
        entry, value, value_type = owners[0]
        reach = set()
        pending = [entry]
        while pending:
            label = pending.pop()
            if label in reach:
                continue
            reach.add(label)
            pending.extend(re.findall(r"\blabel %([A-Za-z0-9._]+)", blocks[label]))
        owned_drop = rf"call void @(sollang_drop_\w+)\({re.escape(value_type)} {re.escape(value)}\)"
        expected_runtime = (
            "sollang_runtime_unmap_text" if value_type == "%sollang.source_text"
            else "sollang_platform_close_owned_file"
        )
        exits = []
        for label in sorted(blocks):
            block = blocks[label]
            if not re.search(r"(?m)^  ret ", block):
                continue
            drops = re.findall(owned_drop, block)
            helper_verified = all(
                f"call void @{expected_runtime}(" in function_body(module, drop) for drop in drops
            )
            if not helper_verified or len(drops) > 1:
                raise ValueError(f"{source}:{label} has an unexpected resource drop")
            exits.append({"block": label, "ownsResource": label in reach, "drops": drops})
        owned = [exit_info for exit_info in exits if exit_info["ownsResource"]]
        if len(owned) != release_count or len(exits) != release_count + 1:
            raise ValueError(f"{source} does not match the original success and failure return paths")
        if any(exit_info["drops"] for exit_info in exits if not exit_info["ownsResource"]):
            raise ValueError(f"{source} released on its failed acquisition path")
        observations.append({"function": source, "ownedValue": value, "type": value_type, "exits": exits})
    return observations


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("module", type=Path)
    parser.add_argument("symbol_set", choices=("original", "current"))
    args = parser.parse_args()
    module = args.module.read_text(encoding="utf-8-sig")
    symbols = {
        "original": ("sollang_m144_s0", "sollang_m144_s6", "sollang_m144_s14", "sollang_m144_s13"),
        "current": ("sollang_fn_writeReturning", "sollang_fn_readReturning", "sollang_fn_mappedLength", "sollang_fn_mappedResult"),
    }
    writer, reader, mapped, mapping_producer = symbols[args.symbol_set]
    result = check_resource(module, [
        ("writeReturning", writer, "sollang_platform_open_owned_write_file", 3),
        ("readReturning", reader, "sollang_platform_open_owned_read_file", 2),
        ("mappedLength", mapped, mapping_producer, 1),
    ])
    if "call %sollang.source_text @sollang_runtime_map_text(" not in function_body(module, mapping_producer):
        raise ValueError("the matching producer does not map SourceText")
    owned_returns = [e for f in result for e in f["exits"] if e["ownsResource"]]
    released = sum(bool(e["drops"]) for e in owned_returns)
    print(json.dumps({"returnsWithLiveOwner": len(owned_returns), "releaseCalls": released, "observations": result}))
    return 0 if released == len(owned_returns) else 1


if __name__ == "__main__":
    raise SystemExit(main())
