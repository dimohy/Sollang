// A page in a browser with Chromium: node browser.mjs PORT KEY BROWSER FOLDER [OPTION]. Prints the protocol that the browser
// reports for every request, what the server says about the version, and whether an echo and 20 requests at the same time
// were right.
//
// KEY is the SHA-256 of the server's public key in base64, which takes the place of the test root. The browser has no
// window, finds no host besides peer.test, has a profile of its own in FOLDER, and is driven over a pair of pipes.
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const [port, key, program, folder, option] = process.argv.slice(2);
const origin = `https://peer.test:${port}`;

// Runs in the page.
async function visit() {
    const pattern = size => Uint8Array.from({ length: size }, (_, at) => at * 7 + Math.floor(at / 251));
    const same = (left, right) => left.length === right.length && left.every((octet, at) => octet === right[at]);
    const ask = async (path, options) => new Uint8Array(await (await fetch(path, { cache: "no-store", ...options })).arrayBuffer());
    const version = new TextDecoder().decode(await ask("/version"));
    const body = pattern(200_000);
    const echoed = same(await ask("/echo", { method: "POST", body }), body);
    const many = await Promise.all(Array.from({ length: 20 }, (_, at) => ask(`/bytes/${1000 + at}`)));
    const used = [...new Set(performance.getEntries().map(entry => entry.nextHopProtocol).filter(name => name))].join();
    return `${used} ${version} ${echoed} ${many.every((part, at) => same(part, pattern(1000 + at)))}`;
}

const profile = await mkdtemp(join(folder, "browser-"));
const browser = spawn(program, [
    "--headless=new", `--user-data-dir=${profile}`, "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
    `--ignore-certificate-errors-spki-list=${key}`, "--host-resolver-rules=MAP peer.test 127.0.0.1,MAP * ~NOTFOUND", "--disable-quic",
    "--disable-background-networking", "--disable-component-update", "--disable-extensions", "--disable-sync", ...(option ? [option] : []), "about:blank",
], { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });
const ended = new Promise(resolve => browser.on("exit", resolve));

const waiting = new Map();
let count = 0, session, rest = "";
browser.stdio[4].setEncoding("utf8").on("data", text => {
    const messages = (rest + text).split("\0");
    rest = messages.pop();
    for (const { id, result, error } of messages.map(message => JSON.parse(message))) {
        waiting.get(id)?.(error ? Promise.reject(new Error(error.message)) : result);
        waiting.delete(id);
    }
});
function send(method, params = {}) {
    browser.stdio[3].write(JSON.stringify({ id: ++count, method, params, sessionId: session }) + "\0");
    return new Promise(resolve => waiting.set(count, resolve));
}

async function evaluate(expression) {
    const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) {
        throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    }
    return result.value;
}

async function drive() {
    const { targetId } = await send("Target.createTarget", { url: "about:blank" });
    session = (await send("Target.attachToTarget", { targetId, flatten: true })).sessionId;
    const { errorText } = await send("Page.navigate", { url: `${origin}/version` });
    if (errorText) {
        throw new Error(errorText);
    }
    while (await evaluate("location.origin + document.readyState") !== `${origin}complete`) {
        await sleep(20);
    }
    const line = await evaluate(`(${visit})()`);
    session = undefined;
    send("Browser.close");
    return line;
}

let line;
try {
    line = await Promise.race([drive(), ended.then(code => `the browser ended with the code ${code}`), sleep(100_000, "the browser needed more than 100 s")]);
} catch (error) {
    line = String(error).split("\n")[0];
}
if (await Promise.race([ended, sleep(5000, "late")]) === "late") {
    // Only the processes that this program has started.
    spawnSync("taskkill", ["/PID", String(browser.pid), "/T", "/F"], { stdio: "ignore" });
    await ended;
}
await rm(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
console.log(line);
process.exit(0);
