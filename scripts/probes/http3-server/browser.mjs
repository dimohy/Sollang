// The scenarios of clients.py in a browser with Chromium, which this program drives over its debugging interface.
// That is a pair of pipes, so nobody else can use it, and the browser ends when this program is gone.
//
// usage: node browser.mjs ADDRESS PORT KEY BROWSER FOLDER SCENARIO[:NUMBER...] ...
//
// KEY is the SHA-256 of the server's public key in base64, which takes the place of the test root: a root would have
// to be installed. The browser has no window, finds no host besides peer.test, and has a profile of its own in
// FOLDER, which is removed at the end. The program prints `ok` when everything was as expected.
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

// Functions of the page. They reach the browser as text and know only each other.

function pattern(size) {
    return Uint8Array.from({ length: size }, (_, at) => at * 7 + Math.floor(at / 251));
}

function random(size) {
    const data = new Uint8Array(size);
    for (let at = 0; at < size; at += 65536) {
        crypto.getRandomValues(data.subarray(at, at + 65536));
    }
    return data;
}

function line(text) {
    return new TextEncoder().encode(`${text}\n`);
}

async function digest(data) {
    const octets = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
    return line(`${data.length} ${octets.toHex()}`);
}

function check(good, text) {
    if (!good) {
        throw new Error(text);
    }
}

async function expect(path, content, options = {}, status = 200) {
    const name = `${options.method ?? "GET"} ${path}`;
    const [response, found] = await fetch(path, { cache: "no-store", signal: AbortSignal.timeout(60_000), ...options })
        .then(async response => [response, new Uint8Array(await response.arrayBuffer())])
        .catch(error => { throw new Error(`${name}: ${error}`); });
    const same = found.length === content.length && found.every((octet, at) => octet === content[at]);
    check(response.status === status && same, `${name} gave ${response.status} with ${found.length} octets`);
    return response;
}

const post = (path, body, content) => expect(path, content, { method: "POST", body });

// A request whose content goes on only after `release`; `begun` tells that the browser has taken the first part.
function upload(path, data, first, options = {}) {
    const [begun, rest] = [Promise.withResolvers(), Promise.withResolvers()];
    const parts = [data.subarray(0, first), data.subarray(first)];
    const body = new ReadableStream({
        async pull(controller) {
            if (parts.length === 1) {
                begun.resolve();
                await rest.promise;
            }
            controller.enqueue(parts.shift());
            if (parts.length === 0) {
                controller.close();
            }
        },
    }, { highWaterMark: 0 });
    const response = fetch(path, { method: "POST", body, duplex: "half", ...options });
    return { response, begun: begun.promise, release: rest.resolve };
}

async function requests() {
    for (const size of [0, 1, 10_000, 100_001]) {
        for (const kind of ["bytes", "pieces", "unsized"]) {
            const length = (await expect(`/${kind}/${size}`, pattern(size))).headers.get("content-length");
            check(length === (kind === "unsized" ? null : String(size)), `content-length ${length} for /${kind}/${size}`);
        }
        const data = random(size);
        await post("/echo", data, data);
        await post("/sha256", data, await digest(data));
        await post("/early", data, line("early"));
        if (size <= 1) {
            // Chromium loses a complete response when it is asked to stop before it has sent all of its content.
            await post("/unread", data, line("unread"));
        }
    }
    // The browser asks for gzip on its own and decodes the content.
    const coded = await expect("/gzip/50000", pattern(50_000));
    check(coded.headers.get("content-encoding") === "gzip", "the response was not coded");
    await expect("/slow/5/20", pattern(500));
    for (const status of [204, 304, 404, 418, 503]) {
        await expect(`/status/${status}`, status === 204 || status === 304 ? [] : line(status), {}, status);
    }
    const head = await expect("/bytes/5000", [], { method: "HEAD" });
    check(head.headers.get("content-length") === "5000", "content-length for HEAD");
    await expect("/nothing", line(404), {}, 404);
    await expect("/echo", line(405), {}, 405);
    const lines = (await (await fetch("/headers", { headers: { "x-first": "1" } })).text()).split("\n");
    check(lines[0] === `GET https ${location.host} /headers` && lines.includes("x-first: 1"), `/headers gave ${lines.join(" | ")}`);
    const aborted = await fetch("/abort/1000");
    check(await aborted.arrayBuffer().then(() => false, () => true), "the aborted response came to an end");
}

async function sequential(count) {
    for (let at = 0; at < count; at++) {
        await expect(`/bytes/${at}`, pattern(at));
    }
}

// All requests are open before the first one ends.
async function concurrent(count, size) {
    const contents = Array.from({ length: count }, () => random(size));
    const uploads = contents.map(data => upload("/sha256", data, 10));
    await Promise.all(uploads.map(each => each.begun));
    await expect("/bytes/10", pattern(10));
    uploads.forEach(each => each.release());
    await Promise.all(uploads.map(async (each, at) => {
        check(await (await each.response).text() === new TextDecoder().decode(await digest(contents[at])), `the digest of request ${at}`);
    }));
}

async function both(size) {
    const data = random(size);
    await Promise.all([post("/sha256", data, await digest(data)), expect(`/bytes/${size}`, pattern(size))]);
}

async function stalled(size) {
    const data = random(size), waiting = upload("/sha256", data, size / 2);
    await waiting.begun;
    await sequential(20);
    await both(200_000);
    waiting.release();
    check(await (await waiting.response).text() === new TextDecoder().decode(await digest(data)), "the upload that waited");
}

// The page does not learn how much of the content the server has read.
async function unread(size) {
    await post("/unread", random(size), line("unread"));
}

async function cancelled() {
    const [reading, writing] = [new AbortController(), new AbortController()];
    const response = await fetch("/slow/1001/20", { signal: reading.signal });
    await response.body.getReader().read();
    reading.abort();
    const given = upload("/sha256", random(100_000), 50_000, { signal: writing.signal });
    await given.begun;
    await expect("/bytes/10", pattern(10));
    writing.abort();
    check(await given.response.then(() => false, () => true), "the cancelled request came to an end");
    await both(100_000);
}

async function shutdown() {
    const response = await fetch("/slow/20/50");
    await expect("/shutdown", line("shutdown"));
    const found = new Uint8Array(await response.arrayBuffer()), expected = pattern(2000);
    check(found.length === 2000 && found.every((octet, at) => octet === expected[at]), "the slow response");
}

// What the server's connection has carried: every request that had a response must have used HTTP/3.
function protocols() {
    return [...new Set(performance.getEntries().map(entry => entry.nextHopProtocol).filter(name => name))].join();
}

const SCENARIOS = { requests, sequential, concurrent, both, stalled, unread, cancelled, shutdown };
const HELPERS = [pattern, random, line, digest, check, expect, upload, sequential, both].join("\n") + `\nconst post = ${post};`;

// The debugging interface: commands with a number each, and their answers. A zero octet ends every message.
class Debugger {
    constructor(commands, answers) {
        this.commands = commands;
        this.waiting = new Map();
        let rest = "";
        answers.setEncoding("utf8").on("data", text => {
            const messages = (rest + text).split("\0");
            rest = messages.pop();
            messages.forEach(message => this.receive(JSON.parse(message)));
        });
    }

    receive({ id, result, error }) {
        this.waiting.get(id)?.(error ? Promise.reject(new Error(error.message)) : result);
        this.waiting.delete(id);
    }

    send(method, params = {}) {
        const id = ++Debugger.count;
        this.commands.write(JSON.stringify({ id, method, params, sessionId: this.session }) + "\0");
        return new Promise(resolve => this.waiting.set(id, resolve));
    }

    // The value of an expression in the page.
    async evaluate(expression) {
        const { result, exceptionDetails } = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
        if (exceptionDetails) {
            throw new Error(`in the page: ${exceptionDetails.exception?.description ?? exceptionDetails.text}`);
        }
        return result.value;
    }

    static count = 0;
}

// Runs the scenarios; `report` learns which one is on its way.
async function drive(browser, origin, words, report) {
    const page = new Debugger(browser.stdio[3], browser.stdio[4]);
    const { targetId } = await page.send("Target.createTarget", { url: "about:blank" });
    page.session = (await page.send("Target.attachToTarget", { targetId, flatten: true })).sessionId;
    const { errorText } = await page.send("Page.navigate", { url: `${origin}/headers` });
    if (errorText) {
        throw new Error(`no page: ${errorText}`);
    }
    while (await page.evaluate("location.origin + document.readyState") !== `${origin}complete`) {
        await sleep(20);
    }
    await page.evaluate("performance.setResourceTimingBufferSize(10000)");
    for (const word of words) {
        const [scenario, ...numbers] = word.split(":");
        report(scenario);
        await page.evaluate(`{\n${HELPERS}\n(${SCENARIOS[scenario]})(${numbers.join()});\n}`);
    }
    report("the end");
    const used = await page.evaluate(`(${protocols})()`);
    if (used !== "h3") {
        throw new Error(`the browser used ${used}`);
    }
    page.session = undefined;
    page.send("Browser.close");
}

function fail(text) {
    throw new Error(text);
}

const [address, port, key, program, folder, ...words] = process.argv.slice(2);
const profile = await mkdtemp(join(folder, "browser-"));
const browser = spawn(program, [
    "--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
    `--origin-to-force-quic-on=peer.test:${port}`, `--ignore-certificate-errors-spki-list=${key}`,
    `--host-resolver-rules=MAP peer.test ${address},MAP * ~NOTFOUND`, "--disable-background-networking", "--disable-component-update",
    "--disable-extensions", "--disable-sync", "about:blank",
], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });
const ended = new Promise(resolve => browser.on("exit", resolve));
let failure = null, place = "the start";
try {
    await Promise.race([drive(browser, `https://peer.test:${port}`, words, name => place = name),
                        ended.then(code => fail(`the browser ended with the code ${code}`)),
                        sleep(130_000).then(() => fail("the browser needed more than 130 s"))]);
} catch (error) {
    failure = error;
}
if (failure || await Promise.race([ended, sleep(5000, "late")]) === "late") {
    // Only the processes that this program has started.
    spawnSync("taskkill", ["/PID", String(browser.pid), "/T", "/F"], { stdio: "ignore" });
    await ended;
}
await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
if (failure) {
    console.error(`${place}: ${failure.message.split("\n")[0]}`);
    process.exit(1);
}
console.log("ok");
process.exit(0);
