"""Runtime inputs needed by Windows ExampleTests outside the source catalog."""
from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path


# These programs load the DLL from their working directory. The self-host
# parser probes also contain the declaration as text, but do not load it.
NATIVE_INTEROP_CASES = frozenset({
    '590-native-c-abi',
    '595-native-call-contexts',
    '597-native-abi-structs',
    '599-native-abi-struct-minimal',
    '600-native-abi-point-return',
    '602-native-abi-sysv-pressure',
    '625-native-try-result',
})
NATIVE_INTEROP_DLL = Path('artifacts/native-interop/native_fixture.dll')


def pin_windows_runtime_inputs(root: Path, selected: Iterable[str], pins: dict[str, str]) -> None:
    """Require the selected runtime dependency without rebuilding a frozen fixture."""
    if NATIVE_INTEROP_CASES.isdisjoint(selected):
        return
    fixture = root / NATIVE_INTEROP_DLL
    if not fixture.is_file() or fixture.stat().st_size == 0:
        raise ValueError(f'CATALOG_NATIVE_FIXTURE_REQUIRED: {fixture}')
    digest = hashlib.sha256(fixture.read_bytes()).hexdigest().upper()
    if pins.setdefault(str(fixture), digest).upper() != digest:
        raise ValueError(f'CATALOG_NATIVE_FIXTURE_DRIFT: {fixture}')
