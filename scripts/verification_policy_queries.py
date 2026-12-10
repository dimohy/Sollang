"""Compare generated policy queries without erasing literals or helper logic."""
import re

from verification_observations import require

TOKENS = r'"(?:[^"\\]|\\.)*"|#[^\r\n]*|[A-Za-z_]\w*|\d+|->|=>|\S'
LABEL = re.compile(r'^    "([^"\r\n]+)" -> println\r?$', re.M)


def source_queries(text):
    text = text.replace('\r\n', '\n')
    imports = dict((alias, module) for module, alias in
                   re.findall(r'^import ([\w.]+) as (\w+)$', text, re.M))
    def tokens(value):
        parts = [p for p in re.findall(TOKENS, value) if not p.startswith('#')]
        return [imports.get(p, p) if i+1 < len(parts) and parts[i+1] == '.' else p
                for i, p in enumerate(parts)]
    require(text.count('\nmain {') == 1, 'POLICY_QUERY_MAIN_SHAPE')
    prefix, body = text.split('\nmain {')
    prefix = '\n'.join(line for line in prefix.splitlines() if not line.startswith('import '))
    parts, helpers, i = tokens(prefix), {}, 0
    while i < len(parts):
        begin = i
        require(re.fullmatch('[A-Za-z_]\w*', parts[i]) is not None, 'POLICY_QUERY_HELPER_SHAPE')
        try:
            opening = parts.index('{', i)
        except ValueError:
            raise ValueError('POLICY_QUERY_HELPER_SHAPE') from None
        depth, i = 1, opening+1
        while depth and i < len(parts):
            depth += (1 if parts[i] == '{' else -1 if parts[i] == '}' else 0)
            i += 1
        require(depth == 0 and parts[begin] not in helpers, 'POLICY_QUERY_HELPER_SHAPE')
        helpers[parts[begin]] = parts[begin:i]
    matches = list(LABEL.finditer(body))
    require(bool(matches) and not body[:matches[0].start()].strip()
            and body.rstrip().endswith('}'), 'POLICY_QUERY_LABEL_SHAPE')
    queries = []
    for i, match in enumerate(matches):
        chunk = body[match.end():matches[i+1].start()] if i+1 < len(matches) else body[match.end():].rstrip()[:-1]
        queries.append((match[1], tokens(chunk)))
    return queries, helpers


def values(stdout, labels):
    stdout = stdout.replace('\r\n', '\n')
    pattern = re.compile('^('+'|'.join(re.escape(s) for s in sorted(set(labels), key=len, reverse=True))+')$', re.M)
    markers = list(pattern.finditer(stdout))
    require([m[1] for m in markers] == labels, 'POLICY_QUERY_VALUE_LABEL_ORDER')
    result = []
    for i, match in enumerate(markers):
        value = stdout[match.end():markers[i+1].start()] if i+1 < len(markers) else stdout[match.end():]
        require(value.startswith('\n'), 'POLICY_QUERY_VALUE_SHAPE')
        value = value[1:]
        if value.endswith('\n'):
            value = value[:-1]
        result.append(value)
    return result


def query_projection(old_source, current_source, old_stdout, current_stdout, migration):
    before, old_helpers = source_queries(old_source)
    after, new_helpers = source_queries(current_source)
    require(all(new_helpers.get(name) == body for name, body in old_helpers.items()),
            'POLICY_QUERY_HELPER_CHANGED')
    old_values = values(old_stdout, [label for label, _ in before])
    new_values = values(current_stdout, [label for label, _ in after])
    positions = {}
    for i, (label, _) in enumerate(after):
        positions.setdefault(label, []).append(i)
    occurrences, last, changed = {}, -1, []
    def rule_locals(label, body):
        if not label.startswith('CodegenCacheKeyPolicy.'):
            return body
        # The exporter used a policy ordinal in these query-local variable
        # names. Normalize only explicit generated rule bindings/references;
        # strings, method names, arguments and all other locals stay exact.
        bindings = {}
        for i, token in enumerate(body[:-1]):
            name = body[i+1]
            if token == '=>' and re.fullmatch(r'rule\d+[A-Za-z_]\w*', name):
                bindings.setdefault(name, '@rule-local-'+str(len(bindings)))
        return [bindings.get(token, token) for token in body]
    for (label, body), value in zip(before, old_values):
        occurrence = occurrences.get(label, 0)
        occurrences[label] = occurrence+1
        require(occurrence < len(positions.get(label, [])), 'POLICY_QUERY_OMITTED')
        index = positions[label][occurrence]
        require(index > last and rule_locals(label, after[index][1]) == rule_locals(label, body),
                'POLICY_QUERY_CHANGED_OR_REORDERED')
        last = index
        if value != new_values[index]:
            require(label == migration['label'] and value == migration['before']
                    and new_values[index] == migration['after'], 'POLICY_QUERY_VALUE_CHANGED')
            changed.append({'label': label, 'occurrence': occurrence+1,
                            'before': value, 'after': new_values[index]})
    return {'originalQueries': len(before), 'currentQueries': len(after), 'missing': [],
            'queryChanges': [], 'valueChanges': changed, 'originalHelpers': len(old_helpers)}
