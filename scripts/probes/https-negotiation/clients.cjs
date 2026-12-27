// The Node.js side of run.py: node clients.cjs <port> <folder>. Prints the protocol of the connection, what the
// server says about the version, and whether an echo and 20 requests at the same time were right.
const https = require('https'), http2 = require('http2'), fs = require('fs'), path = require('path');
const [port, folder] = process.argv.slice(2);
const ca = fs.readFileSync(path.join(folder, 'root.pem'));
const pattern = size => Buffer.from(Uint8Array.from({ length: size }, (_, i) => i * 7 + Math.floor(i / 251)));
const whole = async stream => { const parts = []; for await (const part of stream) parts.push(part); return Buffer.concat(parts); };

async function check(label, protocol, ask) {
  try {
    const version = (await ask('GET', '/version')).toString();
    const body = pattern(200_000);
    const echoed = (await ask('POST', '/echo', body)).equals(body);
    const many = await Promise.all(Array.from({ length: 20 }, (_, i) => ask('GET', `/bytes/${1000 + i}`)));
    console.log(`${label}: ${protocol()} ${version} ${echoed} ${many.every((part, i) => part.equals(pattern(1000 + i)))}`);
  } catch (error) { console.log(`${label}: ${error.stack}`); }
}

async function single(label, options) {
  const agent = new https.Agent({ keepAlive: true, maxSockets: 4, ca, servername: 'peer.test', ...options });
  let chosen;
  await check(label, () => chosen, (method, target, body) => new Promise((resolve, reject) => {
    const request = https.request({ host: '127.0.0.1', port, agent, method, path: target, headers: { host: 'peer.test' } }, response => {
      chosen = response.socket.alpnProtocol;
      whole(response).then(resolve, reject);
    });
    request.on('error', reject);
    request.end(body);
  }));
  agent.destroy();
}

async function multiplexed() {
  const session = http2.connect(`https://127.0.0.1:${port}`, { ca, servername: 'peer.test' });
  session.on('error', error => console.log('session', error.message));
  await check('http2', () => session.alpnProtocol, (method, target, body) => {
    const request = session.request({ ':method': method, ':path': target });
    request.end(body);
    return whole(request);
  });
  await new Promise(resolve => session.close(resolve));
}

(async () => {
  await single('https', { ALPNProtocols: ['http/1.1'] });
  await single('https without ALPN', { ALPNProtocols: [] });
  await multiplexed();
  // Its version depends on the release of Node.js. It gets its trust from the environment, so it has its own process.
  const { status, stdout, stderr } = require('child_process').spawnSync(process.execPath, ['-e', `
    const pattern = ${pattern}, base = 'https://localhost:${port}';
    const ask = async (target, options) => Buffer.from(await (await fetch(base + target, options)).arrayBuffer());
    process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0';
    process.removeAllListeners('warning');
    (async () => {
      const version = (await ask('/version')).toString(), body = pattern(200000);
      const echoed = (await ask('/echo', { method: 'POST', body })).equals(body);
      const many = await Promise.all(Array.from({ length: 5 }, (_, i) => ask('/bytes/' + (1000 + i))));
      console.log('fetch:', ['HTTP/1.1', 'HTTP/2'].includes(version), echoed, many.every((part, i) => part.equals(pattern(1000 + i))));
      process.exit(0);
    })();`], { encoding: 'utf8', timeout: 30_000 });
  process.stdout.write(status === 0 ? stdout : `fetch failed ${status} ${stderr}\n`);
})();
