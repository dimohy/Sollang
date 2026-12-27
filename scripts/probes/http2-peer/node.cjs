// The Node.js side of run.py: node.cjs server|client <port> <folder>. The server ends with its first connection.
const http2 = require('http2'), fs = require('fs'), path = require('path');
const [role, port, folder] = process.argv.slice(2);
const file = name => fs.readFileSync(path.join(folder, name));
const pattern = size => {
  const octets = Buffer.alloc(size);
  for (let i = 0; i < size; i++) octets[i] = (i * 7 + Math.floor(i / 251)) % 256;
  return octets;
};

if (role === 'server') {
  const server = http2.createSecureServer({ key: file('key.pem'), cert: file('leaf.pem') });
  server.on('stream', (stream, head) => {
    const target = head[':path'] || '';
    if (head[':method'] === 'CONNECT' || target === '/echo') {
      stream.respond({ ':status': 200 });
      stream.pipe(stream);
    } else if (target.startsWith('/bytes/')) {
      const body = pattern(Number(target.slice(7)));
      stream.respond({ ':status': 200, 'content-length': body.length });
      stream.end(head[':method'] === 'HEAD' ? undefined : body);
    } else if (target.startsWith('/stream/')) {
      stream.respond({ ':status': 200 }, { waitForTrailers: true });
      stream.on('wantTrailers', () => stream.sendTrailers({ 'x-result': 'complete' }));
      stream.end(pattern(Number(target.slice(8))));
    } else {
      let count = 0;
      stream.on('data', part => { count += part.length; });
      stream.on('end', () => { stream.respond({ ':status': 200 }); stream.end(String(count)); });
    }
  });
  server.on('session', session => session.on('close', () => server.close()));
  server.on('sessionError', error => console.log('session error', error.message));
  server.listen(Number(port), '127.0.0.1', () => console.log('ready'));
} else {
  const session = http2.connect(`https://127.0.0.1:${port}`, { ca: file('root.pem'), servername: 'peer.test' });
  session.on('error', error => console.log('session error', error.message));
  session.on('goaway', code => console.log('goaway', code));
  const ask = (target, body, method = body ? 'POST' : 'GET') => new Promise((resolve, reject) => {
    const stream = session.request({ ':path': target, ':method': method, ':authority': 'peer.test' });
    const parts = [], answer = { trailers: null };
    stream.on('response', head => { answer.status = head[':status']; });
    stream.on('trailers', fields => { answer.trailers = fields['x-result']; });
    stream.on('data', part => parts.push(part));
    stream.on('error', reject);
    stream.on('end', () => resolve({ ...answer, body: Buffer.concat(parts) }));
    stream.end(body);
  });
  const same = (left, right) => Buffer.compare(left, right) === 0;
  (async () => {
    const times = [];
    for (let i = 0; i < 40; i++) {
      const began = process.hrtime.bigint();
      await ask('/');
      times.push(Number(process.hrtime.bigint() - began) / 1e6);
    }
    console.log('small answers', times.sort((a, b) => a - b)[20] < 20 ? 'fast' : `slow ${times[20]}`);
    const large = pattern(3_000_000);
    console.log('download', same((await ask('/bytes/3000000')).body, large));
    console.log('echo', same((await ask('/echo', large)).body, large));
    const streamed = await ask('/stream/100000');
    console.log('trailers', same(streamed.body, pattern(100_000)), streamed.trailers);
    const small = pattern(20_000);
    const all = await Promise.all(Array.from({ length: 250 }, () => ask('/echo', small)));
    console.log('parallel', all.length, all.every(answer => answer.status === 200 && same(answer.body, small)));
    session.close();
  })().catch(error => { console.log('failed', error.message); session.destroy(); });
}
