# HTTP/3 server against independent clients

`run.py` starts the test server for every case, connects independent clients to it and checks what both sides report. The clients are aioquic, .NET (`HttpClient` on MsQuic), Microsoft Edge and `h3.py`, a client that can send every octet wrong on purpose. The QUIC layer below has its own cases in `../quic-server`, whose certificates, relay and runner are used here too.

```
python run.py server.exe                    a Windows program
python run.py server                        a Linux program, started in WSL
python run.py --reference aioquic           the same contract in Python with aioquic, in WSL
python run.py --reference kestrel           the same contract in C# with Kestrel
python run.py server.exe --only shutdown    cases whose name contains the text; --list shows all names
python run.py server.exe --without table    for a server without a dynamic table for QPACK
```

The exit code is 0 when every case passed. The rest of this page is the contract of the server program, `server.slg`. The program uses only the public interface of the library, so a case that fails shows a fault of the library or a missing function. The reference servers follow the contract without its last section.

## Command line

`server name=value ...` with decimal values. An unknown name or a wrong value is an error. The options `port`, `any`, `seconds`, `kind`, `window`, `streamwindow`, `bidi`, `idle` and `retry`, and the files `key.bin`, `chain.bin` and `secret.bin` in the working directory, are those of `../quic-server/README.md`. These options are added:

| name | default | meaning |
|---|---|---|
| `fields` | 16384 | the largest field section of a request, counted as in RFC 9114 4.2.2 |
| `table` | 4096 | octets of the dynamic table that the client may use |
| `blocked` | 16 | streams that may wait for the dynamic table |
| `drain` | 10000 | milliseconds that open requests get after `/shutdown` |
| `stall` | 60000 | milliseconds that a request waits for its client |
| `connections` | 256 | the largest number of connections |
| `read` | 0 | with another value `/sha256` leads to one call of `read` for at most so many octets at every event Readable, instead of calls until nothing is left |
| `names` | 0 | with 1 the server answers only for `https://peer.test:PORT` and gives any other request the status 421 |

The SETTINGS frame announces `fields`, `table` and `blocked` unchanged. A server without a dynamic table knows neither `table` nor `blocked` and announces 0 or nothing for both; the cases of the group `table` do not apply to it, all others do. QUIC versions 1 and 2 are accepted. The only application protocol is `h3`.

## Output

One line per event, written out at once. Lines with another first word are ignored.

| line | meaning |
|---|---|
| `listening PORT` | the socket is open |
| `cancelled PATH CODE` | the client has reset the request for `PATH`, or asked to stop the response, with this decimal code while the program was still busy with it; one line per request |
| `malformed PATH`, `stalled PATH`, `disconnected PATH` | the request ended early because of its content, because its client kept the server waiting, or with the connection |
| `shutdown` | the answer to `/shutdown` was given, or the time limit is over |
| `done` | everything is closed; the program then ends with exit code 0 and nothing on the error output |
| `failed REASON` | the program could not start or go on; it ends with exit code 1 |

## Requests

`N` and `MS` are decimal numbers. The pattern is that of `../quic-server/README.md`. Octets have the type `application/octet-stream`, lines have `text/plain` and end with LF. A response has `content-length` unless the table says something else.

| request | response with the status 200 |
|---|---|
| `GET /bytes/N` | `N` octets of the pattern |
| `GET /pieces/N` | the same, written in pieces of 10,000 octets |
| `GET /unsized/N` | the same in pieces and without `content-length` |
| `GET /gzip/N` | the same in one gzip member, with `content-encoding: gzip` and `vary: accept-encoding`; status 406 when `accept-encoding` does not contain `gzip` |
| `GET /slow/N/MS` | `N` pieces with the next 100 octets of the pattern each, written `MS` milliseconds apart, without `content-length` |
| `GET /abort/N` | `N` octets of the pattern without `content-length`; then the program aborts the response, which resets the stream with H3_INTERNAL_ERROR |
| `GET /status/N` | the line `N` with the status `N`, without content for 204, 205 and 304 |
| `GET /headers` | the line `METHOD SCHEME AUTHORITY PATH`, then one line `name: value` for each other field in the order of the request; several `cookie` fields are joined to one |
| `POST /echo` | the content of the request, sent back while it arrives, without `content-length` |
| `POST /sha256` | the line `COUNT SHA256` after the whole content was read |
| `POST /early` | the line `early`, complete before the program reads the content; it then reads the content to its end |
| `POST /unread` | the line `unread`; the program never reads the content, so the client is asked to stop with H3_NO_ERROR if it has not sent everything |
| `GET /shutdown` | the line `shutdown`; then the graceful shutdown starts |
| `GET /close` | none; the program closes all connections at once with H3_NO_ERROR and ends |

`HEAD` for a path of `GET` gives the same fields without content. Another path gives the status 404 with the line `404`, another method the status 405 with the line `405`.

A request that expects `100-continue` gets the interim response 100 when the program starts to read and nothing has arrived yet. No request may delay another one, on the same or on another connection: neither one whose content does not arrive nor one whose response is not read.

The graceful shutdown sends GOAWAY on all connections, answers the requests below its identifier to their end, resets later ones with H3_REQUEST_REJECTED and closes each connection with H3_NO_ERROR soon after its last response was delivered, at the latest after `drain` milliseconds.

## Where RFC 9114 leaves a choice

* A malformed request is a stream error of type H3_MESSAGE_ERROR or gets the status 400. It does not end the connection. Only a request whose content does not match its `content-length` reaches the program, which then gets an error when it reads, as soon as more content has arrived than announced.
* A field section that cannot be decoded ends the connection with QPACK_DECOMPRESSION_FAILED. Where RFC 9204 does not demand this, for example for a cut section or a number that is too large, it may also end only the stream with this code.
* A request with too large a field section gets the status 431, or a stream error of type H3_EXCESSIVE_LOAD. The connection goes on.
* When the client resets a request, the server resets the response with H3_REQUEST_CANCELLED, or with H3_REQUEST_REJECTED if the program has not seen the request. When the client asks to stop a response, the server resets it with the code of the client.
* Before the server asks the client to stop because the program does not read the content, it may discard content for up to two seconds. That helps browsers: Edge 159 never delivers a complete response when it is asked to stop before it has sent everything, so the scenarios for all servers give it `/unread` only with content that fits into one packet.
* A method that the program does not know is no error of the protocol; CONNECT gets a status of 400 or above.
* The server never pushes.

## Limits of the library's server

`limits.py` demands them of `server.slg` only.

* Every final response has a `date`. The status 405 comes with `allow`, and CONNECT gets the status 501, except for the authority `echo.test:443`, which stands for a tunnel that sends back everything. The program tries to end the tunnel with trailers, which the library refuses.
* `/echo` sends the trailers of the request back. A client that does not accept them gets the response without them.
* After `/early` the program still gets the trailers of the request and prints the line `trailers PATH NUMBER` with the number of their fields. Then it cancels the request, which changes nothing any more.
* `GET /active` gives the line `NUMBER` with the number of the open requests of all clients, this one included.
* For `HEAD /pieces/N` the program writes the content as for `GET`, and the library drops it.
* The limit for the encoded octets of a field section is four times that of the decoded fields, because the Huffman codes of rare octets are that long.
* A request whose client keeps the server waiting for longer than `stall` is reset with H3_REQUEST_CANCELLED, or with H3_REQUEST_REJECTED while its head is not complete. The server waits for the rest of the head after its first octet, for content that the program wants, and for the acknowledgment of the response. A client that goes on slowly is served. A request also has to wait for its turn, so its time begins anew while the client sends or takes at least ten octets a second of other requests, except in the middle of a head. Less than that does not count, nor do octets behind a gap, of streams that the server has refused, or of the control stream.
* A response whose head is larger than the client permits is reset with H3_INTERNAL_ERROR, because the program gives it up. The connection goes on.
* After a complete response the server discards the content that the program has not read. It asks the client to stop with H3_NO_ERROR after two seconds, after 1 MiB, or at once when `content-length` announces more than that.
* A client that sends more than 4,096 elements without any effect on one connection since its last head or octet of content is closed with H3_EXCESSIVE_LOAD. Such elements are frames of unknown types on request streams and on the control stream, DATA frames without content, unidirectional streams of unknown types, and Stream Cancellations beyond one for each request. It does not matter in what pieces they arrive.
* With more than 15 of 16 `connections` in use the one that was unused for the longest time gets GOAWAY and is closed, at once when a client comes, and later one every two seconds that was unused for so long. PING does not count as use.
* After GOAWAY a client has half a second to read what it has received last. Then the server closes the connection.

## Files

| file | purpose |
|---|---|
| `run.py` | the reference servers and what they are known to do differently |
| `clients.py` | cases with aioquic, .NET and the browser |
| `protocol.py` | cases with `h3.py` that follow the rules |
| `hostile.py` | cases that break a rule of RFC 9114, 9204 or 7541 on purpose, with the error code that must follow |
| `limits.py` | cases for the limits of the library's server |
| `h3.py`, `stage.py` | the client in which every octet can be chosen, and the surroundings of one case |
| `client.py`, `peer.cs`, `browser.mjs` | the scenarios of `clients.py` with aioquic, `HttpClient` and Edge |
| `reference.py`, `kestrel.cs` | servers that follow this contract, to prove the clients |

The runner needs what `../quic-server/README.md` lists, and besides that Node 22 or later and Microsoft Edge, Google Chrome or the browser with Chromium that `PEER_BROWSER` names. The browser runs without a window, with a temporary profile below `artifacts/active/http/peers`, and finds no host besides the test server. The runner starts it for a case and ends it afterwards; it never touches another browser.
