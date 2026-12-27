"""../http3-server/reference.py, which also sends the trailers of a request to /echo back, as the library's server does."""
import asyncio, importlib.util, pathlib, sys
from aioquic.h3.events import HeadersReceived

specification = importlib.util.spec_from_file_location("server", pathlib.Path(__file__).resolve().parent.parent / "http3-server/reference.py")
server = sys.modules["server"] = importlib.util.module_from_spec(specification)
specification.loader.exec_module(server)
receive = server.Http.handle_event


def handle_event(http, event):
    """Keeps the second field section of each stream."""
    known, items = http.__dict__.setdefault("sections", {}), receive(http, event)
    for item in items:
        if isinstance(item, HeadersReceived):
            known.setdefault(item.stream_id, []).append(item.headers)
    return items


async def echo(request):
    request.begin(200, ("content-type", server.OCTETS))
    while data := await request.read():
        request.write(data)
        await request.sent()
    sections = request.owner.http.sections[request.stream]
    if len(sections) > 1:
        request.owner.http.send_headers(request.stream, sections[1], True)
        request.owner.transmit()
    else:
        request.write(b"", True)


server.Http.handle_event = handle_event
server.ROUTES["echo"] = ("POST", 0, echo)

if __name__ == "__main__":
    asyncio.run(server.main())
