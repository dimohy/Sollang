"""Keep historical library inputs distinct from the current compiler's library."""
from pathlib import Path

from verification_observations import require


def library_pins(root, inputs):
    """Select original paths, never infer missing inputs from the current tree."""
    pins = {}
    for name, digest in inputs.items():
        path = root / name
        if path.suffix == '.slg' and path.is_relative_to(root / 'stdlib'):
            key = path.relative_to(root).as_posix()
            require('..' not in path.parts and key not in pins, 'STDLIB_HISTORY_PATH')
            pins[key] = digest.upper()
    require(bool(pins), 'STDLIB_HISTORY_EMPTY')
    return pins


def check_library_history(hashes, original, root, historical, archive_path, archive):
    """Prove each old byte from disk or the exact changed-file archive."""
    hashes.hash(Path(__file__))
    current = {}
    for path in (root / 'stdlib').rglob('*.slg'):
        require(path.resolve().is_relative_to(root / 'stdlib'), 'STDLIB_HISTORY_PATH')
        current[path.relative_to(root).as_posix()] = hashes.hash(path)
    require(bool(historical) and historical.keys() <= current.keys(), 'STDLIB_HISTORY_REMOVAL')
    changed = sorted(name for name, digest in historical.items() if current[name] != digest)
    expected = {str(original / name) for name in changed}
    require({name for name in archive if Path(name).is_relative_to(original / 'stdlib')} == expected,
            'STDLIB_HISTORY_ARCHIVE_SCOPE')
    for name in changed:
        saved = archive[str(original / name)]
        path = Path(saved['path']).resolve()
        require(path == archive_path.parent / name and path.is_relative_to(archive_path.parent)
                and hashes.hash(path) == saved['sha256'].upper() == historical[name],
                'STDLIB_HISTORY_ARCHIVE_INPUT')
    return current, changed, sorted(current.keys() - historical.keys())


def verify_library_transition(review, old, new, snapshot, archive):
    """Bind both runs to their full input sets and both current compiler builds."""
    from verification_stdlib_source_preflight import validate

    def selected(ref):
        return review.linked(dict(ref, path=str(review.source_root / ref['path'])))

    root = review.source_root
    plan = selected(snapshot)
    restored = review.linked(archive)
    old_pins = library_pins(review.root, old['inputHashes'])
    new_pins = library_pins(root, new['inputHashes'])
    current, changed, added = check_library_history(
        review.hashes, review.root, root, old_pins, review.local(archive['path']), restored['inputs'])
    require(plan.get('schemaVersion') == 1 and plan['historical'] == old_pins
            and plan['current'] == new_pins == current and (changed or added)
            and plan['changed'] == changed and plan['added'] == added,
            'STDLIB_HISTORY_VERSION_CHANGED')
    for side in ('managed', 'selfhost'):
        view = selected(review.manifest['buildViews'][side])
        build = selected(plan[side])
        require(view['actualBuildRecord'] == plan[side]
                and build.get('status') == 'passed' and build.get('processesStopped') is True
                and build.get('inputsStable') is True
                and library_pins(root, build['inputHashes']) == current, 'STDLIB_HISTORY_BUILD_CHANGED')
    preflight = selected(plan['preflight'])
    require(library_pins(root, preflight['inputHashes']) == current, 'STDLIB_HISTORY_PREFLIGHT_CHANGED')
    validate(root, review.local(root / plan['preflight']['path']))
    return old_pins, current
