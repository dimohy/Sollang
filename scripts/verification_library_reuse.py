"""Reuse only identical, closed library rejection commands and pinned streams."""
import copy
import hashlib
import json
from pathlib import Path

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()

def require(value, message):
    if not value:
        raise ValueError('LIBRARY_REUSE_' + message)

def admit(path, contract, compiler, root, native, *, input_resolver=None):
    path, root, compiler = Path(path).resolve(), Path(root).resolve(), Path(compiler).resolve()
    record = json.loads(path.read_bytes())
    require(record.get('status') == 'passed' and record.get('completed') == record.get('total') == 8
            and record.get('inputsStable') is True and record.get('processesStopped') is True, 'NOT_CLOSED')
    pins = record['inputHashes']
    for name,digest in pins.items():
        source = Path(name) if input_resolver is None else Path(input_resolver(name, digest))
        require(source.is_file() and sha(source) == digest, 'INPUT_DRIFT:' + name)
    require(pins.get(str(compiler)) == sha(compiler), 'COMPILER')
    origins = []
    for name in pins:
        if Path(name).suffix == '.json':
            value = json.loads(Path(name).read_bytes())
            if isinstance(value,dict) and isinstance(value.get('cases'),list) and 'positive' in value:
                origins.append(value)
    require(any(all(origin.get(k) == contract.get(k) for k in
                    ('cases','target','optimization','jobs','wholeCaseSeconds')) for origin in origins), 'CONTRACT')
    rows = {}
    for case in contract['cases']:
        previous = [row for row in record['cases'] if row['id'] == case['id']]
        require(len(previous) == 1 and previous[0].get('passed') is True and previous[0].get('exit') == 1, 'CASE')
        matches = [p for p in record['processes'] if len(p.get('command',[])) > 2
                   and p['command'][1:3] == ['build',str(root/case['source'])]]
        require(len(matches) == 1, 'PROCESS')
        process = matches[0]
        command = list(process['command'])
        require('-o' in command, 'COMMAND')
        command[command.index('-o')+1] = '<owned-output>'
        expected = [str(compiler),'build',str(root/case['source']),'-o','<owned-output>',
                    '--library','--target','windows-x64','--llvm',str(root/'.tools/llvm-22.1.8'),
                    '--jobs','1','-O0']
        if native:
            expected += ['--stdlib',str(root/'stdlib')]
        require(command == expected, 'COMMAND')
        require(process.get('exit') == 1 and process.get('shutdownConfirmed') is True
                and process.get('durationMilliseconds',181000) <= 180000, 'PROCESS_EXIT')
        for stream in ('stdout','stderr'):
            log = Path(process[stream+'Path'])
            require(log.is_file() and sha(log) == process[stream+'Sha256'], 'STREAM_HASH')
        require(Path(process['stdoutPath']).read_bytes() == b'', 'STDOUT')
        require(Path(process['stderrPath']).read_text(encoding='utf-8-sig') == previous[0]['stderr'], 'STDERR')
        rows[case['id']] = dict(copy.deepcopy(previous[0]),reused=True,
                               reusedResult=str(path),reusedResultSha256=sha(path))
    return rows, [path,*map(Path,pins)]
