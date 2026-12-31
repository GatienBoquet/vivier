// load.mjs URL METHOD HEADERS BODY CONNECTIONS SECONDS: prints [requests per second, median and 99th percentile in ms].
import http from 'node:http'

const [url, method, headers, body, connections, seconds] = process.argv.slice(2)
const options = { method, headers: { ...JSON.parse(headers), 'content-length': Buffer.byteLength(body) }, agent: new http.Agent({ keepAlive: true, maxSockets: +connections }) }
const times = []
const ask = () => new Promise((resolve, reject) => {
  const start = performance.now()
  http.request(url, options, (answer) => {
    if (answer.statusCode > 299) reject(new Error(`status ${answer.statusCode}`))
    answer.resume().on('end', () => { times.push(performance.now() - start); resolve() })
  }).on('error', reject).end(body)
})
const start = performance.now(), end = start + 1000 * seconds
await Promise.all(Array.from({ length: +connections }, async () => { while (performance.now() < end) await ask() }))
const elapsed = (performance.now() - start) / 1000
times.sort((a, b) => a - b)
console.log(JSON.stringify([times.length / elapsed, times[Math.floor(times.length * 0.5)], times[Math.floor(times.length * 0.99)]]))
process.exit(0)
