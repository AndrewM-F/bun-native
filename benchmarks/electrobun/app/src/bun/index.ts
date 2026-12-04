import { BrowserWindow, Utils } from 'electrobun/main'
import { writeFileSync } from 'node:fs'
import { isAbsolute } from 'node:path'
import { inputControl } from './input-control.ts'

const output = process.env['EB_OUTPUT']
if (!output) throw new Error('EB_OUTPUT is required')
const inputMode = process.env['EB_INPUT_MODE']
if (inputMode && inputMode !== 'trial' && inputMode !== 'calibration')
  throw new Error('EB_INPUT_MODE must be trial or calibration')
const inputReady = process.env['EB_INPUT_READY']
if (inputMode && (!inputReady || !isAbsolute(inputReady)))
  throw new Error('Input mode requires an absolute EB_INPUT_READY path')
const inputNonce = inputMode ? crypto.randomUUID() : undefined
const input = inputNonce ? inputControl(inputNonce, inputMode === 'calibration') : undefined
const milestones = {
  mainProcessStartEpochMs: performance.timeOrigin,
  mainEntryMs: performance.now(),
}
const server = Bun.serve({
  port: 0,
  hostname: '127.0.0.1',
  async fetch(request) {
    const headers = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' }
    if (request.method === 'OPTIONS') return new Response(null, { headers })
    const url = new URL(request.url)
    if (input && url.pathname === '/input/status' && request.method === 'GET') {
      const status = input.status(url.searchParams.get('nonce'))
      return new Response(status ? JSON.stringify(status) : 'invalid nonce', {
        headers,
        status: status ? 200 : 403,
      })
    }
    if (input && url.pathname === '/input/ready' && request.method === 'POST') {
      const accepted = input.ready(url.searchParams.get('nonce'), await request.text())
      return new Response(accepted ? 'ok' : 'invalid readiness', {
        headers,
        status: accepted ? 200 : 409,
      })
    }
    if (input && url.pathname === '/input/error' && request.method === 'POST') {
      if (url.searchParams.get('nonce') !== inputNonce)
        return new Response('invalid nonce', { headers, status: 403 })
      writeFileSync(
        output!,
        JSON.stringify({ ...milestones, windowCreatedMs, error: await request.text() }, null, 2) +
          '\n'
      )
      setTimeout(() => Utils.quit(), 50)
      return new Response('ok', { headers })
    }
    if (input && url.pathname === '/input/click' && request.method === 'POST') {
      const accepted = input.click(url.searchParams.get('nonce'), await request.text())
      return new Response(accepted ? 'ok' : 'invalid click', {
        headers,
        status: accepted ? 200 : 409,
      })
    }
    if (input && url.pathname === '/input/finish' && request.method === 'POST') {
      const result = input.finish(url.searchParams.get('nonce'))
      if (!result) return new Response('incomplete input scenario', { headers, status: 409 })
      writeFileSync(
        output!,
        JSON.stringify({ ...milestones, windowCreatedMs, input: result }, null, 2) + '\n'
      )
      setTimeout(() => Utils.quit(), 50)
      return new Response('ok', { headers })
    }
    if (!input && url.pathname === '/report') {
      const view = JSON.parse(await request.text())
      writeFileSync(
        output,
        JSON.stringify(
          {
            ...milestones,
            windowCreatedMs: windowCreatedMs,
            bunVersion: Bun.version,
            bunRevision: Bun.revision,
            ...view,
          },
          null,
          2
        ) + '\n'
      )
      setTimeout(() => Utils.quit(), 50)
      return new Response('ok', { headers })
    }
    return new Response('not found', { status: 404, headers })
  },
})
const query = new URLSearchParams({ port: String(server.port) })
if (inputMode && inputNonce) {
  query.set('input', inputMode)
  query.set('nonce', inputNonce)
}
for (const key of ['iterations', 'rotations', 'mounts', 'rows'])
  if (process.env[`EB_${key.toUpperCase()}`])
    query.set(key, process.env[`EB_${key.toUpperCase()}`]!)
const window = new BrowserWindow({
  title: 'Bun Native matched renderer workload',
  url: `views://mainview/index.html?${query}`,
  frame: { width: 640, height: 720, x: 200, y: 100 },
})
const windowCreatedMs = performance.now()
if (inputMode && inputReady && inputNonce)
  writeFileSync(
    inputReady,
    JSON.stringify({
      port: server.port,
      pid: process.pid,
      nonce: inputNonce,
      mode: inputMode,
      argv: process.argv.slice(0, 3),
    }) + '\n',
    { flag: 'wx', mode: 0o600 }
  )
void window
