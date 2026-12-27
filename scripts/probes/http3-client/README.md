# HTTP/3 client against independent and scripted servers

`run.py` starts the client program for every case, lets it work with a server and checks what both sides report. The servers are builds of `../http3-server/server.slg`, aioquic, Kestrel, and `hostile.py`, which can send any octets on any stream in any order. The QUIC layer below has its own cases in `../quic-client`, whose scripted server, runner and relay are used here too.

```
python run.py client.exe                        a Windows program
python run.py client                            a Linux program, started in WSL
python run.py client.exe --server server.exe    also works with this build of ../http3-server/server.slg; can be repeated
python run.py --reference aioquic               the same contract in Python with aioquic, in WSL
python run.py --reference strict                the same with another HTTP/3 layer, which proves the cases that aioquic fails
python run.py client.exe --only goaway          cases whose name contains the text; --list shows all names
python run.py client.exe --without kestrel      leaves out the cases of a group, the word before the colon
python run.py client.exe --server server.exe --speed    only measures, see speed.py
```

The exit code is 0 when every case passed. The rest of this page is the contract of the client program, `client.slg`. The program uses only the public interface of the library, so a case that fails shows a fault of the library or a missing function.

## Command line

`client name=value ...` with decimal values unless the table says something else. An unknown name or a wrong value is an error.

| name | default | meaning |
|---|---|---|
| `host` | 127.0.0.1 | IPv4 address of the server |
| `port` | required | UDP port of the server |
| `six` | 0 | 1 takes the address `::1` instead of `host` |
| `name` | peer.test | the host that the certificate has to name, also an IPv4 or IPv6 address |
| `authority` | empty | what the requests name as their server; empty leaves the choice to the library |
| `now` | 0 | the time for the certificates in seconds since 1970 |
| `versions` | 12 | the digits name the offered versions of QUIC, the preferred one first |
| `seconds` | 60 | time limit for the whole program |
| `budget` | 20000 | deadline of `connect` in milliseconds |
| `handshake` | 10000 | time limit for the handshake in milliseconds |
| `idle` | 30000 | idle timeout in milliseconds |
| `window`, `streamwindow` | 0 | octets that the server may send ahead of the program, for all responses together and for each one; 0 keeps the values of the library |
| `requests` | -1 | the most requests that are open at the same time; -1 keeps the value of the library |
| `bidi`, `uni` | 0, 16 | streams that the server may have open at the same time |
| `encoded`, `fields`, `count` | 0 | the limits of a header or trailer section of a response: octets as sent, octets as counted by RFC 9114 4.2.2, number of fields; 0 keeps the values of the library |
| `interim` | 32 | interim responses that may come before a response |
| `stall` | 60000 | milliseconds that a request waits for the server; 0 sets no limit |
| `busy` | 0 | milliseconds that the program works after every event, without a call of the library |
| `poll` | 0 | 1 calls `next` only with deadlines in the past |
| `zero` | 0 | 1 also reads with a limit of 0 and of -1 before every other read, which must take nothing and change nothing |

The working directory holds `root.der`, the trusted root certificate, and `script.txt`.

## Script

One step per line, done in this order after the handshake. Requests are numbered from 1 in the order of the script. `N`, `MS` and `CODE` are decimal numbers, `R` is the number of a request. The pattern is that of `../quic-server/README.md`.

| step | what the program does |
|---|---|
| `get PATH`, `head PATH` | begins a request without content |
| `ask METHOD PATH` | the same with any method |
| `post PATH N` | begins a request with the first `N` octets of the pattern as its content, which declares their number |
| `unsized PATH N` | the same without the declaration |
| `expect PATH N` | like `post`, with `expect: 100-continue`; the content waits for the status 100, or for one second |
| `connect HOST:PORT N` | begins a CONNECT request; after a status from 200 to 299 the program sends `N` octets of the pattern and ends its side |
| `decode PATH` | GET with the `accept-encoding` of `std.net.http.content`; the content goes through its decoder. Only one such request can run at a time |
| `open PATH N` | begins a POST request that declares `N` octets and sends nothing by itself; `open PATH -` declares nothing |
| `tunnel HOST:PORT` | begins a CONNECT request and sends nothing by itself |
| `many N K PATH` | makes `N` GET requests, never more than `K` at the same time, and waits for their end; they have no numbers |
| `field NAME VALUE` | adds a field to the next request; `VALUE` is the rest of the line, in which `%` and two hexadecimal digits stand for one octet |
| `fill N` | adds the field `x-fill` with `N` letters `a` to the next request |
| `write R N` | gives the next `N` octets of the pattern to request `R` and waits for room if necessary; when the request ends before they were taken, it prints `refused R closed` |
| `finish R` | ends the content of request `R` |
| `finish R NAME VALUE` | ends it with a trailer section of this one field |
| `cancel R CODE` | gives up request `R`; nothing is printed for it any more. A `CODE` of 18 digits or more stands for 2^62, which no frame can carry |
| `hold R`, `resume R` | leaves the content of response `R` unread; reads it again |
| `read N` | from now on every event leads to one call of `read` for at most `N` octets, instead of calls until nothing is left. Nothing is read after `stopped` then |
| `wait` | goes on when all requests are over that are not on hold |
| `wait R` | goes on when request `R` is over |
| `reply R` | goes on when the response to request `R` has begun, or when the request is over |
| `arrived R N` | goes on when `N` octets of response `R` were read, or when the request is over |
| `leaving` | goes on after the event GoAway |
| `end` | goes on when the connection has ended |
| `run MS` | serves the connection for some milliseconds |
| `work MS` | calls nothing of the library for some milliseconds |
| `note WORD` | prints `note WORD`, so that the server of the case knows how far the script is |
| `active` | prints `active N`, the number of requests that are not over |
| `gone R` | uses the name of request `R`, which is over, for `write`, `finish`, `finishWith`, `read` and `trailers`, prints `gone R` and the five results, and then calls `cancel` with it. The results should be `closed closed closed closed none` |
| `late` | calls `next` with a deadline in the past and prints `late true` or `late false`, whether there was an event |
| `interrupt` | calls `next` with a requested cancellation and prints `next cancelled`, or `next` and what came instead |
| `again` | calls `next` after the end and prints `again ended CAUSE CODE` |
| `shutdown MS` | calls `shutdown` with a deadline after so many milliseconds |
| `close` | ends the script |

The steps do not wait for each other unless the table says so: several requests before a `wait` run at once. A request for which the server has no room yet is begun after the event Openable. At the end of the script the program calls `close` of the library, which discards what QUIC has not sent yet, even the end of a request. So a case that looks at the last thing that the client sends ends its script with `end` and closes the connection itself, or uses `shutdown`.

When the connection has ended, the steps that wait go on at once and all others are still done. A step can learn of the end before the event Stopped, so `refused R closed` can come before `stopped`.

The program reads a response as soon as its head has arrived, and after that at every event Readable.

## Output

One line per event, written out at once.

| line | meaning |
|---|---|
| `connected VERSION` | the handshake is complete; `VERSION` is 1 or 2 |
| `interim R STATUS` | an interim response |
| `reply R STATUS` | the head of the response |
| `field R NAME VALUE` | a field of the head before it, in its order. In `VALUE` the octets below 0x20 and above 0x7E and the percent sign are written as `%` and two hexadecimal digits |
| `end R COUNT SHA256` | the response is complete; its content has `COUNT` octets with this digest in hexadecimal |
| `trailer R NAME VALUE` | a trailer field, after the `end` |
| `cancelled R CAUSE` | the request ended early: `reset CODE`, `unprocessed`, `malformed`, `too-large`, `stalled` or `disconnected` |
| `part R COUNT SHA256` | the content that was read before; it comes directly before `cancelled` when there was any |
| `refused R REASON` | a call was refused: `closed`, `out-of-order`, `wrong-length`, `head-too-large`, `leaving` or `unwanted`. After a refused begin the request is over. For content that the program sends by itself only `unwanted` is printed, once: the server takes no more of it, and the response goes on. After `closed` a `cancelled` tells more |
| `invalid R` | the library made no head for the request |
| `busy` | a request had to wait for Openable; printed once |
| `busy again` | Openable came although not one request could begin; no case expects it |
| `goaway` | the server takes no more requests on this connection |
| `stopped CAUSE CODE` | the connection is over |
| `many COMPLETE LOST COUNT` | the end of `many`: complete responses with the status 200, other ends, and the octets of the complete ones |
| `done` | the script is done; the program ends with exit code 0 and nothing on the error output |
| `failed REASON` | the program could not start or go on; it ends with exit code 1. `REASON` is `ended CAUSE CODE`, `options`, `timed-out`, or `arguments`, `root`, `script` and the like |

The causes of `stopped` and `ended` are those of `../quic-client`: `peer-application` or `peer-transport` (the server sent CONNECTION_CLOSE of type 0x1d or 0x1c), `local-application`, `local-transport` (the client closed because of an error or because it was done), `peer-reset` (a stateless reset), `idle` or `handshake`.

## What the cases demand beyond the RFCs

* A request without content declares nothing, except POST, PUT and PATCH, which declare 0 (RFC 9110 8.6).
* The client announces neither a dynamic table nor blocked streams for QPACK, uses none, sends no MAX_PUSH_ID and lets the server open no bidirectional stream. The cases do not depend on this where a client may do otherwise; `strict` keeps to it, aioquic does not.
* The end of a stream before the response is a stream error with the code H3_MESSAGE_ERROR, a push on any stream a connection error with the code H3_ID_ERROR, and so on: wherever the RFCs leave a choice, the case names the code of the library's client. Codes that an RFC does not name by itself are in a list with alternatives.
* A request is `stalled` only when the server is the reason. These do not count: time that the program needs, a response that has arrived and that the program has not read, content that goes on slowly, time in which the server goes on with other requests, content that waits for the credit of the whole connection while that grows, and a window that is full of responses that the program has not read. For the third and the fourth of these the server has to go on by at least ten octets a second. Octets behind a gap, of streams that the client has refused, and of the control stream do not count.
* A complete response is never lost: neither by a program that reads it late, nor by anything that the server sends after it on its stream, nor by the end of the connection.
* Responses that the program does not read stop no other one, however many requests are open. There are never more than `requests`, and the window has room for the window of so many streams.
* A program that calls `read` once for each event gets every response that is complete, also when the connection ends meanwhile: `stopped` comes when nothing is left to read.
* A valid GOAWAY that comes in one datagram with an error is told before the end of the connection.
* The client replaces a `CODE` that no frame can carry by H3_REQUEST_CANCELLED.
* The interim responses of a request may be as large together as `fields` permits for one. That limits the memory that they take before the program asks for them.
* Elements without an effect count together, however they arrive: also streams that end inside their type, a GOAWAY frame that repeats the last one, and instructions of QPACK that change nothing. One Stream Cancellation for each request is no such element, because a server with a dynamic table has to send it for a request that the client gives up.
* Openable comes only when a request can begin.
* A response to a request of which nothing has left is an error of the connection, whether of QUIC or of HTTP/3.
* A control frame that declares more than 8 octets is refused by its length, before its content has arrived.
* A status from 600 to 999 is no reason to refuse a response (RFC 9110 15). All other values that are not three digits from 100 on, and 101, are.

## Groups

`control`, `stream`, `section`, `head` and `message` are violations by their place. `limits`, `request`, `calls`, `accepted`, `tunnel`, `reset`, `complete`, `cancel`, `time`, `goaway`, `places`, `end`, `connect` and `options` say what they are about. `aioquic`, `kestrel` and `Sollang N`, the build of the `N`th `--server`, are the contract with that server, and `relay` is the same with losses and other faults on the way.

A case for which `run.py` lists a known difference of a reference is printed as `known` when it fails, and as a failure when it passes, so the lists stay exact.

`--speed` measures requests and octets per second with the Sollang servers, for the client and for aioquic side by side. There is no limit that can fail, and no comparison with HTTPS over TCP.

## Files

| file | purpose |
|---|---|
| `run.py` | the servers and references, and what the references are known to do differently |
| `contracts.py` | the cases that every contract server has to serve, directly |
| `behaviour.py` | cases with the scripted server that follow the rules, some of them in unusual ways |
| `violations.py` | cases that break a rule of RFC 9114, 9204, 9000 or 9110 on purpose, with the error code that must follow |
| `limits.py` | cases for the limits of the client, and for its memory |
| `endings.py` | resets, cancellation, time, GOAWAY and the end of the connection |
| `faults.py` | the contract servers behind the relay of `../quic-server` |
| `speed.py` | measurements without a limit |
| `hostile.py`, `stage.py` | the server in which every octet can be chosen, and the surroundings of one case |
| `client.slg` | the test program |
| `reference.py`, `layers.py` | the program of this contract with aioquic, and its two HTTP/3 layers |
| `trailers.py`, `trailers.cs` | reference servers that send the trailers of a request back, which those of `../http3-server` do not do |

The runner needs what `../quic-server/README.md` lists.
