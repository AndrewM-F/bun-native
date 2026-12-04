import assert from 'node:assert/strict'
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join } from 'node:path'
import { parseArgs } from 'node:util'
import { decodePng } from '../../tests/native/png.ts'

const { values } = parseArgs({
  options: {
    launcher: { type: 'string' },
    helper: { type: 'string' },
    output: { type: 'string' },
    direct: { type: 'boolean', default: false },
  },
  strict: true,
})
if (
  process.platform !== 'darwin' ||
  !values.launcher ||
  !values.helper ||
  !values.output ||
  ![values.launcher, values.helper, values.output].every(isAbsolute)
)
  throw new Error('Expected macOS and absolute launcher, helper and output paths')
if (existsSync(values.output)) throw new Error('Output already exists')
mkdirSync(values.output, { recursive: true })
const output = values.output
const startedAt = Date.now()
const readyFile = join(output, 'ready.json')
const reportFile = join(output, 'report.json')
const bundleBun = join(dirname(values.launcher), 'bun')
const bundleEntry = join(dirname(dirname(values.launcher)), 'Resources/app/bun/index.js')
const command = values.direct ? [bundleBun, bundleEntry] : [values.launcher]
const child = Bun.spawn(command, {
  stdout: Bun.file(join(output, 'stdout.log')),
  stderr: Bun.file(join(output, 'stderr.log')),
  env: {
    ...process.env,
    EB_OUTPUT: reportFile,
    EB_INPUT_READY: readyFile,
    EB_INPUT_MODE: 'calibration',
  },
})
const result: Record<string, unknown> = {
  status: 'running',
  launcherPid: child.pid,
  launchMode: values.direct ? 'direct-bundled-bun' : 'self-extracting-launcher',
}
let verifiedInput: { pid: number; command: string; started: string } | undefined
const save = () =>
  writeFileSync(join(output, 'preflight.json'), JSON.stringify(result, null, 2) + '\n')

function processRows() {
  const ps = Bun.spawnSync(['ps', '-axo', 'pid=,ppid=,uid=,comm='], {
    stdout: 'pipe',
    stderr: 'pipe',
    timeout: 5000,
  })
  if (ps.exitCode !== 0) throw new Error('Process inventory failed')
  return ps.stdout
    .toString()
    .split('\n')
    .flatMap((line) => {
      const match = /^\s*(\d+)\s+(\d+)\s+(\d+)\s+(.*)$/.exec(line)
      return match
        ? [
            {
              pid: Number(match[1]),
              parent: Number(match[2]),
              uid: Number(match[3]),
              command: match[4]!,
            },
          ]
        : []
    })
}

function identity(pid: number) {
  const row = processRows().find((entry) => entry.pid === pid)
  if (!row || row.uid !== process.getuid?.())
    throw new Error('Input process identity is unavailable')
  const expected = realpathSync(join(dirname(values.launcher!), 'bun'))
  if (realpathSync(row.command) !== expected)
    throw new Error('Input process executable does not match the private bundle')
  const start = Bun.spawnSync(['ps', '-p', String(pid), '-o', 'lstart='], {
    stdout: 'pipe',
    stderr: 'pipe',
    timeout: 5000,
  })
  const started = start.stdout.toString().trim()
  const milliseconds = Date.parse(started)
  if (start.exitCode !== 0 || !Number.isFinite(milliseconds) || milliseconds < startedAt - 2000)
    throw new Error('Input process was not freshly launched')
  return { pid, command: expected, started }
}

function descendants(root: number, rows = processRows()) {
  const owned = new Set([root])
  for (let changed = true; changed;) {
    changed = false
    for (const row of rows)
      if (owned.has(row.parent) && !owned.has(row.pid)) {
        owned.add(row.pid)
        changed = true
      }
  }
  return rows.filter((row) => owned.has(row.pid))
}

try {
  const deadline = performance.now() + 45_000
  while (!existsSync(readyFile)) {
    if (performance.now() > deadline) throw new Error('Fixture did not become ready')
    await Bun.sleep(100)
  }
  const ready = JSON.parse(readFileSync(readyFile, 'utf8')) as {
    pid: number
    port: number
    nonce: string
    mode: string
    argv: string[]
  }
  assert(
    Number.isInteger(ready.pid) &&
      Number.isInteger(ready.port) &&
      ready.port > 0 &&
      ready.port < 65536
  )
  assert(ready.mode === 'calibration' && typeof ready.nonce === 'string' && ready.nonce.length > 0)
  const rows = processRows()
  verifiedInput = identity(ready.pid)
  let owned = descendants(ready.pid, rows)
  result['inputProcess'] = verifiedInput
  result['inputArgv'] = ready.argv
  result['launcherExitCode'] = child.exitCode
  result['launcherProcesses'] = descendants(child.pid, rows)
  const ancestry = []
  for (let pid = ready.pid, depth = 0; pid > 1 && depth < 16; depth++) {
    const row = rows.find((entry) => entry.pid === pid)
    if (!row) break
    ancestry.push(row)
    pid = row.parent
  }
  result['inputAncestry'] = ancestry
  let viewReady = false
  while (!viewReady) {
    if (performance.now() > deadline) throw new Error('Input view did not become ready')
    const response = await fetch(
      `http://127.0.0.1:${ready.port}/input/status?nonce=${encodeURIComponent(ready.nonce)}`
    )
    if (!response.ok) throw new Error('Input view status failed')
    const state = (await response.json()) as { ready?: boolean; label?: string; clicks?: number }
    viewReady = state.ready === true && state.label === 'Clicked' && state.clicks === 0
    if (!viewReady) await Bun.sleep(100)
  }
  let windows: { pid: number; id: number; title: string | null; bounds: unknown }[] = []
  while (!windows.length) {
    if (performance.now() > deadline) throw new Error('No owned onscreen window')
    assert.deepEqual(identity(ready.pid), verifiedInput, 'Input process identity changed')
    owned = descendants(ready.pid)
    if (!owned.length || owned.length > 256) throw new Error('Invalid owned process inventory')
    const inventory = Bun.spawnSync([values.helper, ...owned.map((row) => String(row.pid))], {
      stdout: 'pipe',
      stderr: 'pipe',
      timeout: 5000,
    })
    if (inventory.exitCode !== 0)
      throw new Error('Owned-window inventory failed: ' + inventory.stderr.toString())
    windows = JSON.parse(inventory.stdout.toString())
    if (!windows.length) await Bun.sleep(100)
  }
  assert.equal(windows.length, 1, 'Expected exactly one owned onscreen window')
  const window = windows[0]!
  assert(
    owned.some((row) => row.pid === window.pid) && Number.isSafeInteger(window.id) && window.id > 0
  )
  const screenshot = join(output, 'window.png')
  assert.deepEqual(
    identity(ready.pid),
    verifiedInput,
    'Input process identity changed before capture'
  )
  const capture = Bun.spawnSync(['screencapture', '-x', '-o', `-l${window.id}`, screenshot], {
    stdout: 'pipe',
    stderr: 'pipe',
    timeout: 10000,
  })
  if (capture.exitCode !== 0)
    throw new Error('Owned window capture failed: ' + capture.stderr.toString())
  const image = decodePng(readFileSync(screenshot))
  const colors = new Set<number>()
  for (let y = 0; y < image.height; y += Math.max(1, Math.floor(image.height / 30)))
    for (let x = 0; x < image.width; x += Math.max(1, Math.floor(image.width / 30)))
      colors.add(image.rgb(x, y))
  assert(colors.size > 1, 'Captured window contains no visible variation')
  Object.assign(result, {
    window,
    processes: owned,
    image: { width: image.width, height: image.height, sampledColors: colors.size },
  })
  const finish = await fetch(
    `http://127.0.0.1:${ready.port}/input/finish?nonce=${encodeURIComponent(ready.nonce)}`,
    { method: 'POST' }
  )
  assert.equal(finish.status, 200, 'Calibration must finish with no clicks')
  const exit = await Promise.race([child.exited, Bun.sleep(30000).then(() => null)])
  const afterFinish = processRows()
  result['afterFinish'] = {
    launcher: afterFinish.find((row) => row.pid === child.pid) ?? null,
    input: afterFinish.find((row) => row.pid === ready.pid) ?? null,
    inputParent: afterFinish.find((row) => row.pid === ancestry[1]?.pid) ?? null,
    reportExists: existsSync(reportFile),
  }
  assert.equal(exit, 0, 'Fixture must exit cleanly')
  const report = JSON.parse(readFileSync(reportFile, 'utf8'))
  assert.deepEqual(report.input, { clicks: 0, label: 'Clicked', calibration: true })
  Object.assign(result, {
    status: 'passed',
    inputPid: ready.pid,
    processes: owned,
    window,
    image: { width: image.width, height: image.height, sampledColors: colors.size },
    exit,
  })
} catch (error) {
  result['status'] = 'failed'
  result['error'] = error instanceof Error ? (error.stack ?? error.message) : String(error)
  throw error
} finally {
  if (result['status'] !== 'passed' && verifiedInput) {
    try {
      assert.deepEqual(identity(verifiedInput.pid), verifiedInput)
      process.kill(verifiedInput.pid, 'SIGKILL')
    } catch {
      // It has exited or no longer has the verified identity.
    }
  }
  if (child.exitCode === null) {
    child.kill('SIGKILL')
    await Promise.race([child.exited, Bun.sleep(5000)])
  }
  save()
}
