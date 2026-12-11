// Bounded replacement stress. Every path, including the sentinel, is owned by this run.
import {
  existsSync,
  mkdirSync,
  readFileSync,
  renameSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs'
import { spawn, spawnSync } from 'node:child_process'
import { isAbsolute, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const base = process.env.BN_REFS_RACE_ROOT
if (!base || !isAbsolute(base)) throw new Error('Expected an absolute private race root')
const root = join(base, 'round')
const victim = join(root, 'victim')
const entry = join(victim, 'entry')
const staged = join(root, 'staged')
const sentinel = join(root, 'sentinel')
const ready = join(root, 'ready')

if (process.argv[2] === '--worker') {
  let swaps = 0
  const deadline = Date.now() + 1500
  while (Date.now() < deadline && existsSync(victim)) {
    try {
      renameSync(entry, staged)
      symlinkSync(sentinel, entry, 'junction')
      swaps++
      if (swaps === 1) writeFileSync(ready, 'ready')
      rmSync(entry, { recursive: true, force: true })
      if (existsSync(victim)) renameSync(staged, entry)
    } catch {
      // The tested remover is intentionally racing this worker.
    }
  }
  console.log(JSON.stringify({ swaps }))
  process.exit(0)
}

const runtime = process.env.BN_REFS_RACE_RUNTIME
const script = process.env.BN_REFS_RACE_SCRIPT
if (!runtime || !isAbsolute(runtime) || !script || !isAbsolute(script))
  throw new Error('Missing runtime or script')
const compiled = process.env.BN_REFS_RACE_COMPILED === '1'
const results = []
for (let iteration = 0; iteration < 8; iteration++) {
  mkdirSync(join(victim, 'entry'), { recursive: true })
  mkdirSync(sentinel)
  writeFileSync(join(sentinel, 'preserve.txt'), 'untouched')
  const worker = spawn(process.execPath, [process.argv[1], '--worker'], {
    env: process.env,
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let output = ''
  worker.stdout.setEncoding('utf8')
  worker.stdout.on('data', (chunk) => {
    output += chunk
  })
  const finished = new Promise((resolve, reject) => {
    worker.on('error', reject)
    worker.on('close', (code) => resolve(code))
  })
  const start = Date.now()
  while (!existsSync(ready) && Date.now() - start < 5000) await delay(10)
  if (!existsSync(ready)) {
    worker.kill()
    await finished
    throw new Error('Replacement worker did not establish a junction')
  }
  const test = spawnSync(runtime, compiled ? [] : [script], {
    env: { ...process.env, BN_REFS_ROOT: root, BN_REFS_SINGLE: '1' },
    encoding: 'utf8',
    timeout: 10000,
  })
  const workerCode = await finished
  const swaps = JSON.parse(output).swaps
  const sentinelIntact =
    existsSync(join(sentinel, 'preserve.txt')) &&
    readFileSync(join(sentinel, 'preserve.txt'), 'utf8') === 'untouched'
  results.push({
    iteration,
    swaps,
    workerCode,
    exit: test.status,
    error: test.error?.message ?? null,
    stdout: test.stdout,
    stderr: test.stderr,
    sentinelIntact,
  })
  if (workerCode !== 0 || swaps < 1 || test.status !== 0 || !sentinelIntact) {
    console.log(JSON.stringify({ root, results }, null, 2))
    process.exit(1)
  }
  rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 })
}
console.log(JSON.stringify({ root, results }, null, 2))
