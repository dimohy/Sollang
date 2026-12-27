# One TLS listener for HTTP/1.1 and HTTP/2

`server.slg` serves both versions on one port with `std.net.http.negotiated_server`, and `run.py` checks it against scripted peers and independent clients. The client chooses the version with ALPN, and the server prefers `h2`.

```
python run.py server.exe                          the cases without the clients of the library
python run.py server.exe client.exe peer.exe      with ../https-client/client.slg and ../http2-peer/peer.slg
python run.py server.exe --only shutdown          cases whose name contains the text; --list shows all names
python run.py server.exe --workers 2              the number of cases at the same time, 4 by default
```

A Linux program needs a runner on Linux. The scripted peers need the Python packages `cryptography`, `h2` and `hpack`. The other clients are curl, .NET 10 (`HttpClient`), Node.js and Chrome or Edge without a window; `PEER_BROWSER` can name the browser. The cases of a client that is missing are skipped with a line that says so, also those of a curl without HTTP/2. The exit code is 0 when every case passed.

## How one program serves both

`handshake` returns `Http1` or `Http2`, and each has a loop of its own: `single` answers one request after the other, `multiplexed` handles the events of `next`. The two have different requests, so they share only `answer`, which gets the method, the target and the whole content and returns the status and the content of the response. Everything around it, such as heads and content that is on its way, belongs to the version.

| request | response |
|---|---|
| `GET /version` | `HTTP/1.1` or `HTTP/2` |
| `GET /bytes/N` | `N` octets of a pattern |
| `POST /echo` | the content of the request |
| content above 4 MiB | status 413 |
| anything else | status 404 |

Calls for a connection wait for its client. Several clients at the same time therefore need several workers: `main` asks `limitParallelWorkers` for them, and `parallel` runs `work` in each one with the same server. `work` repeats `accept`, `handshake` and the loop of the connection. Four rules of the language shape this:

- The callback has to be one call that starts with the item, and its other arguments have to be names: `{ worker -> work(site) }`. Both compilers run a callback of another form for one item after the other, without a message. Then one silent client stops all others.
- `limitParallelWorkers` can only be called in `main`.
- A callback cannot change a value outside, and its lines appear only when all workers are done. So nothing in the program can tell the workers to stop. This one looks between two connections whether somebody has connected to a second port.
- `shutdown` and `close` consume the server, which all callbacks share. So no callback may call them, and they come after `parallel`.

`serve` is a simpler `work` that ends at a deadline. `docs/SPEC.md` prints it as the sample of the module, together with `talk` and the lines with `parallel`, and `run.py` checks that the documents and the program have the same lines.

## The start of the program

`case.bin` has nine little-endian 32-bit integers, which are the fields of `Case`. `key.bin` and `chain.bin` hold the P-256 key and the certificates. The program prints `listening`, one line for each connection, and at the end the number of connections:

| line | meaning |
|---|---|
| `http/1.1 requests=N end=REASON`, `h2 requests=N end=REASON` | a connection has ended after `N` complete responses |
| `http/1.1 requests=N broken=REASON` | it has ended within a request or its response |
| `refused=REASON` | the handshake has failed; `local 120` is the alert no_application_protocol |
| `refused by http2=local 120` | `http2.Options` has refused a stream of another protocol |
| `open`, `shutdown` | in the case of a shutdown: a response has begun, and the listener is closed |
| `served=N` | all connections that were accepted |
