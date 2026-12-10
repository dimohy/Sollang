"""Check the original 1745 indexed-value and complete-parent LLVM invariants."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
VALUE = r'%[A-Za-z0-9_.$-]+'
STRUCT = r'%sollang\.struct\.[A-Za-z0-9_.$-]+'
SYMBOL = r'@(?:"[^"\r\n]+"|[A-Za-z0-9_.$-]+)'


def require(condition, code):
    if not condition:
        raise ValueError(code)


def symbol_name(value):
    value = value[1:]
    if value.startswith('"'):
        value = value[1:-1]
        value = re.sub(r'\\([0-9A-Fa-f]{2})', lambda m: chr(int(m[1], 16)), value)
    return value


def program(text):
    matches = list(re.finditer(
        r'(?ms)^define [^\n]*\bi32 @sollang_start\(\)(?: local_unnamed_addr)? \{\r?\n(.*?)^}', text))
    require(len(matches) == 1, 'READONLY_PROGRAM_ENTRY')
    return matches[0].group(1), matches[0].start(1)


def facts(text):
    body, offset = program(text)
    definitions = dict(re.findall(r'(?m)^\s*(' + VALUE + r') = ([^\r\n]+)', body))
    aliases = {value: match[1] for value, expression in definitions.items()
               if (match := re.fullmatch(r'freeze ' + STRUCT + r' (' + VALUE + r')', expression))}

    def root(value):
        seen = set()
        while value in aliases:
            require(value not in seen, 'READONLY_ALIAS_CYCLE')
            seen.add(value)
            value = aliases[value]
        return value

    indexed = {}
    for value, expression in definitions.items():
        match = re.match(r'load (' + STRUCT + r'), ptr (' + VALUE + r')\b', expression)
        if match and definitions.get(match[2], '').startswith('getelementptr ' + match[1] + ','):
            indexed[value] = match[1]
    require(bool(indexed), 'READONLY_INDEXED_VALUE_MISSING')
    drops = []
    for call in re.finditer(r'call void (' + SYMBOL + r')\(([^\r\n]*)\)', body):
        if not symbol_name(call[1]).startswith('sollang_drop_'):
            continue
        argument = re.fullmatch('(' + STRUCT + r') (' + VALUE + ')', call[2])
        require(argument is not None, 'READONLY_DROP_SIGNATURE')
        require(root(argument[2]) not in indexed, 'READONLY_INDEXED_VALUE_DROP')
        drops.append({'symbol': call[1], 'type': argument[1], 'value': argument[2],
                      'offset': offset + call.start()})
    return body, offset, definitions, indexed, drops, root


def managed(text):
    _, _, _, indexed, _, _ = facts(text)
    require(any(value.startswith('%dynamic_inline_item') for value in indexed),
            'READONLY_MANAGED_INDEXED_VALUE_MISSING')
    return {'indexedValues': sorted(indexed), 'noIndexedValueDrop': True}


def native(text):
    body, offset, definitions, indexed, drops, root = facts(text)
    require(len(drops) == 1, 'READONLY_COMPLETE_OWNER_DROP_COUNT')
    drop = drops[0]
    require(drop['type'] not in set(indexed.values()), 'READONLY_INCOMPLETE_PARENT_DROP')
    owner = root(drop['value'])
    require(owner in definitions, 'READONLY_OWNER_DEFINITION_MISSING')
    dependencies = {value: set(re.findall(VALUE, expression)) & definitions.keys()
                    for value, expression in definitions.items()}
    for value in indexed:
        pending, seen = [value], set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            pending.extend(dependencies[current] - seen)
        require(owner in seen, 'READONLY_OWNER_NOT_INDEX_PARENT')
    outputs = list(re.finditer(r'call void @sollang_runtime_print_i32\(', body))
    require(len(outputs) >= 2, 'READONLY_SCALAR_OUTPUTS_MISSING')
    require(drop['offset'] > offset + outputs[-1].start(), 'READONLY_EARLY_PARENT_DROP')
    return {'indexedValues': sorted(indexed), 'completeOwnerDrops': 1,
            'completeParentDrop': drop, 'lastScalarOutputOffset': offset + outputs[-1].start()}


def indexed_drop_mutant(text):
    proof = native(text)
    _, _, _, indexed, _, _ = facts(text)
    value = proof['indexedValues'][0]
    item_type = indexed[value]
    candidates = [match[1] for match in re.finditer(
        r'(?m)^define [^\r\n]*?void (' + SYMBOL + r')\(' + re.escape(item_type) + r' ' + VALUE + r'\)', text)
        if symbol_name(match[1]).startswith('sollang_drop_')]
    require(len(candidates) == 1, 'READONLY_INDEXED_DROP_HELPER_MISSING_OR_AMBIGUOUS')
    at = proof['completeParentDrop']['offset']
    call = 'call void ' + candidates[0] + '(' + item_type + ' ' + value + ')\n  '
    return text[:at] + call + text[at:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--managed-llvm', type=Path, required=True)
    parser.add_argument('--native-llvm', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    require(output.is_relative_to(ROOT / 'artifacts') and not output.exists(),
            'READONLY_RESULT_BOUNDARY_OR_EXISTS')
    paths = [args.managed_llvm.resolve(), args.native_llvm.resolve(), Path(__file__).resolve(),
             ROOT / 'scripts/contracts/evidence/source13293/owner19431-qualified/qualification.json',
             ROOT / 'scripts/contracts/evidence/source13293/owner19431-qualified/raw/owner19409-managed8/structural-check.json']
    sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest().upper()
    pins = {str(path): sha(path) for path in paths}
    original = json.loads(paths[3].read_bytes())
    require(original['native1745StructuralCompleted'] == original['native1745StructuralTotal'] == 1
            and original['indexedDropMutationRejected'] == original['indexedDropMutationTotal'] == 1,
            'READONLY_ORIGINAL_NATIVE_CONTRACT_CHANGED')
    require(json.loads(paths[4].read_bytes())['check'] == 'no-dynamic-indexed-item-drop',
            'READONLY_ORIGINAL_MANAGED_CONTRACT_CHANGED')
    result = {'schemaVersion': 1, 'status': 'running', 'completed': 0, 'total': 3,
              'fixtureId': '1745-readonly-same-indexed-item-scalar-projections', 'inputHashes': pins,
              'newCompilerInvocations': 0, 'newRuntimeExecutions': 0, 'phaseCompletionCredit': 0,
              'claimsGoalComplete': False, 'cases': []}
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        result['cases'].append({'id': 'managed-no-indexed-item-drop', 'status': 'passed',
                                **managed(paths[0].read_text(encoding='utf-8-sig'))})
        result['completed'] += 1
        native_text = paths[1].read_text(encoding='utf-8-sig')
        result['cases'].append({'id': 'native-late-complete-parent-drop', 'status': 'passed',
                                **native(native_text)})
        result['completed'] += 1
        mutant = indexed_drop_mutant(native_text)
        try:
            native(mutant)
        except ValueError as error:
            require(str(error) == 'READONLY_INDEXED_VALUE_DROP', 'READONLY_MUTANT_WRONG_FAILURE')
        else:
            raise ValueError('READONLY_INDEXED_DROP_MUTATION_ACCEPTED')
        mutant_path = output.with_name(output.stem + '.indexed-drop-negative.ll')
        require(not mutant_path.exists(), 'READONLY_MUTANT_EXISTS')
        mutant_path.write_text(mutant, encoding='utf-8', newline='\n')
        result['cases'].append({'id': 'native-indexed-drop-mutation-rejected', 'status': 'passed',
                               'failureId': 'READONLY_INDEXED_VALUE_DROP',
                               'mutant': {'path': str(mutant_path), 'sha256': sha(mutant_path)}})
        result['completed'] += 1
        result['status'] = 'passed'
    except ValueError as error:
        result.update(status='failed', failureId=str(error))
    result['inputHashesEnd'] = {str(path): sha(path) for path in paths}
    result['inputsStable'] = result['inputHashesEnd'] == pins
    if not result['inputsStable']:
        result.update(status='failed', failureId='READONLY_INPUT_CHANGED')
    result['observedAtUtc'] = datetime.now(timezone.utc).isoformat()
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: result[key] for key in ('status', 'completed', 'total', 'inputsStable')}))
    return 0 if result['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
