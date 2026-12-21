"""Generate small independent dictionary and frame vectors using the system libzstd."""
from ctypes import CDLL, c_size_t, c_int, c_void_p, create_string_buffer
import json

lib = CDLL("libzstd.so.1")

def bind(name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn

ptr, size = c_void_p, c_size_t
train = bind("ZDICT_trainFromBuffer", size, ptr, size, ptr, ptr, c_int)
pack = bind("ZSTD_compress_usingDict", size, ptr, ptr, size, ptr, size, ptr, size, c_int)
unpack = bind("ZSTD_decompress_usingDict", size, ptr, ptr, size, ptr, size, ptr, size)
encode = bind("ZSTD_createCCtx", ptr)()
decode = bind("ZSTD_createDCtx", ptr)()
assert encode and decode
try:
    def sample(i):
        return f'event={i % 7} department=accounts owner=user-{i % 17} object=report-{i % 5}.csv action=read status=200\n'.encode()

    samples = [sample(i) for i in range(256)]
    sizes = (size * len(samples))(*map(len, samples))
    buf = create_string_buffer(512)
    length = train(buf, len(buf), b"".join(samples), sizes, len(samples))
    assert 0 < length <= len(buf)
    trained = buf.raw[:length]
    prefix = b"event=6 department=accounts owner=user-0 object=report-1.csv action=read status=200\n"
    result = {"version": lib.ZSTD_versionNumber()}
    for key, dictionary in [("trained", trained), ("prefix", prefix)]:
        text = sample(34)
        output = create_string_buffer(1024)
        used = pack(encode, output, len(output), text, len(text), dictionary, len(dictionary), 5)
        assert 0 < used < len(text)
        frame = output.raw[:used]
        assert unpack(decode, output, len(output), frame, len(frame), dictionary, len(dictionary)) == len(text)
        assert output.raw[:len(text)] == text
        assert unpack(decode, output, len(output), frame, len(frame), None, 0) > len(output)
        result[key] = dict(dictionary=list(dictionary), frame=list(frame), expected=text.decode(),
                           identity=int.from_bytes(dictionary[4:8], "little") if key == "trained" else 0)
    print(json.dumps(result))
finally:
    bind("ZSTD_freeCCtx", size, ptr)(encode)
    bind("ZSTD_freeDCtx", size, ptr)(decode)
