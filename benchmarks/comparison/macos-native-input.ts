import assert from 'node:assert/strict'
import { existsSync, mkdirSync, readFileSync, realpathSync, statSync, writeFileSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'
import { parseArgs } from 'node:util'
import { decodePng } from '../../tests/native/png.ts'
import { expectedNodes, INPUT_LABEL, WINDOW_TITLE } from '../solid/workload.ts'
import { captureWindow, labelHasContrast, labelRegion, stableLabel } from './macos-pixels.ts'
import { calibratePixels, pixelDistance } from './pixel-observer.ts'

const { values } = parseArgs({
  options: {
    app: { type: 'string' },
    host: { type: 'string' },
    platform: { type: 'string' },
    output: { type: 'string' },
    reference: { type: 'string' },
  },
  strict: true,
})
if (
  process.platform !== 'darwin' ||
  !values.app ||
  !values.host ||
  !values.platform ||
  !values.output ||
  ![values.app, values.host, values.platform, values.output].every(isAbsolute) ||
  (values.reference !== undefined && !isAbsolute(values.reference))
)
  throw new Error('Expected macOS and absolute app, host, helper and output paths')
if (existsSync(values.output)) throw new Error('Output already exists')
mkdirSync(values.output, { recursive: true })
const output = values.output
const host = realpathSync(values.host)
const app = realpathSync(values.app)
const evidence = join(output, 'native.jsonl')
const reportPath = join(output, 'application.json')
const nonce = crypto.randomUUID()
const child = Bun.spawn(
  [
    app,
    '--host',
    host,
    '--output',
    reportPath,
    '--nonce',
    nonce,
    '--mode',
    'aot',
    '--iterations',
    '10',
    '--rotations',
    '10',
    '--mounts',
    '2',
    '--rows',
    '32',
    '--input-latency',
  ],
  {
    stdout: Bun.file(join(output, 'stdout.log')),
    stderr: Bun.file(join(output, 'stderr.log')),
    env: { ...process.env, BUN_NATIVE_EVIDENCE_LOG: evidence, BUN_NATIVE_EVIDENCE_NONCE: nonce },
  }
)
const result: Record<string, unknown> = {
  status: 'running',
  pid: child.pid,
  mode: 'aot',
  calibration: !values.reference,
  timingScope:
    'Click-helper start to completed owned-window capture and decode; includes observer overhead and is not physical presentation',
}
const save = () =>
  writeFileSync(join(output, 'result.json'), JSON.stringify(result, null, 2) + '\n')
const request = { app_pid: child.pid, host, title: WINDOW_TITLE }
type NativeState = {
  status: string
  host: { pid: number }
  window: {
    id: number
    frame: [number, number, number, number]
    titledContentSize: [number, number]
  }
}
let state: NativeState | undefined

function call<T>(executable: string, args: string[], allowNotReady = false): T {
  const processResult = Bun.spawnSync([executable, ...args], {
    stdout: 'pipe',
    stderr: 'pipe',
    timeout: 10000,
  })
  let response: unknown
  try {
    response = JSON.parse(processResult.stdout.toString())
  } catch {
    throw new Error('Helper returned invalid JSON: ' + processResult.stderr.toString())
  }
  if (!response || typeof response !== 'object' || Array.isArray(response))
    throw new Error('Helper returned a non-object result')
  const status = 'status' in response ? response.status : undefined
  if (processResult.exitCode !== 0 || (!allowNotReady && status && status !== 'ready'))
    throw new Error('Helper failed: ' + JSON.stringify(response))
  return response as T
}
function platform(action: string, expected?: unknown, extra: Record<string, unknown> = {}) {
  return call<NativeState>(
    values.platform!,
    [JSON.stringify({ ...request, action, ...(expected ? { expected } : {}), ...extra })],
    action === 'observe'
  )
}
function events() {
  if (!existsSync(evidence)) return []
  if (statSync(evidence).size > 4_194_304) throw new Error('Native evidence exceeds the bound')
  return readFileSync(evidence, 'utf8')
    .split('\n')
    .slice(0, -1)
    .map((line) => JSON.parse(line) as Record<string, unknown>)
}
const rows = Array.from({ length: 32 }, (_, id) => ({ id, text: `Row ${id}` }))
async function waitPaint(label: string) {
  const until = performance.now() + 15_000
  while (performance.now() < until) {
    const matches = events().filter(
      (event) =>
        event.nonce === nonce &&
        event.type === 'rendered' &&
        event.stage === 'native-paint' &&
        event.window_id === 1
    )
    for (const event of matches) {
      try {
        assert.deepEqual(event.nodes, expectedNodes(rows, label))
        return event
      } catch {
        /* Other revisions may be present before the requested tree. */
      }
    }
    if (child.exitCode !== null) throw new Error('Application exited before expected paint')
    await Bun.sleep(25)
  }
  throw new Error('Expected native paint was not observed: ' + label)
}

try {
  const deadline = performance.now() + 30_000
  while (!state || state.status !== 'ready') {
    if (performance.now() > deadline || child.exitCode !== null)
      throw new Error('Native window did not become ready')
    state = platform('observe')
    if (state.status !== 'ready') await Bun.sleep(100)
  }
  const initialPaint = await waitPaint('Initial')
  state = platform('activate', state)
  const window = state.window as {
    id: number
    frame: [number, number, number, number]
    titledContentSize: [number, number]
  }
  assert(Number.isSafeInteger(window.id) && window.id > 0)
  const side = (window.frame[2] - window.titledContentSize[0]) / 2
  const top = window.frame[3] - window.titledContentSize[1] - side
  let first = captureWindow(window.id, join(output, 'initial-1.png'))
  const region = labelRegion(first.image, {
    width: window.frame[2],
    height: window.frame[3],
    contentTop: top,
    contentLeft: side,
  })
  const baselineObservations: {
    captureMs: number
    contrast: boolean
    distance?: number
    stable?: boolean
  }[] = [{ captureMs: first.durationMs, contrast: labelHasContrast(first.image, region) }]
  result['baselineObservations'] = baselineObservations
  const baselineDeadline = performance.now() + 10_000
  let second: typeof first | undefined
  while (baselineObservations.length < 30 && performance.now() < baselineDeadline) {
    second = captureWindow(
      window.id,
      join(output, `initial-${baselineObservations.length + 1}.png`)
    )
    const assessment = stableLabel(first.image, second.image, region)
    baselineObservations.push({
      captureMs: second.durationMs,
      contrast: labelHasContrast(second.image, region),
      ...assessment,
    })
    if (assessment.stable) break
    first = second
    second = undefined
  }
  assert(second, 'Stable nonblank initial label pixels were not observed')
  let observer: ReturnType<typeof calibratePixels> | undefined
  if (values.reference)
    observer = calibratePixels(
      first.image,
      second.image,
      decodePng(readFileSync(values.reference)),
      region
    )
  const layoutEvent = events().find(
    (event) =>
      event.nonce === nonce &&
      event.type === 'layout' &&
      event.stage === 'native-paint' &&
      event.window_id === 1 &&
      event.tree_revision === initialPaint.tree_revision
  )
  assert(layoutEvent, 'Expected the initial native layout')
  const layout = layoutEvent.layout as {
    viewport: [number, number]
    nodes: {
      node_id: number
      bounds: [number, number, number, number]
      ancestor_clip: [number, number, number, number]
    }[]
  }
  const button = layout.nodes.find((node) => node.node_id === 5)
  assert(
    button && layout.viewport.length === 2 && layout.viewport.every(Number.isFinite),
    'Expected the fixture button layout'
  )
  for (const [x, y, width, height] of [button.bounds, button.ancestor_clip])
    assert(
      [x, y, width, height].every(Number.isFinite) &&
        100 >= x &&
        100 < x + width &&
        75 >= y &&
        75 < y + height,
      'Click must be within the painted and unclipped button'
    )
  result['window'] = window
  result['initialPaint'] = initialPaint
  result['captureBaselineMs'] = [first.durationMs, second.durationMs]
  const started = performance.now()
  result['click'] = platform('click', state, { x: 100, y: 75, viewport: layout.viewport })
  const samples: { elapsedMs: number; captureMs: number; state: string; distance: number }[] = []
  let observed = false
  while (performance.now() - started < 10_000 && samples.length < 30) {
    const path = join(output, `observed-${samples.length}.png`)
    const shot = captureWindow(window.id, path)
    const distance = pixelDistance(first.image, shot.image, region)
    const classification = observer
      ? observer.classify(shot.image).state
      : distance > Math.max(0.002, pixelDistance(first.image, second.image, region) * 4)
        ? 'clicked'
        : 'initial'
    samples.push({
      elapsedMs: performance.now() - started,
      captureMs: shot.durationMs,
      state: classification,
      distance,
    })
    result['observations'] = samples
    if (classification === 'clicked') {
      observed = true
      break
    }
  }
  assert(observed, 'Clicked label pixels were not observed')
  result['commandStartToObservedMs'] = samples.at(-1)!.elapsedMs
  result['region'] = region
  await waitPaint(INPUT_LABEL)
  const clicks = events().filter(
    (event) =>
      event.nonce === nonce &&
      event.type === 'click' &&
      event.stage === 'bun-application' &&
      event.target === 'benchmark-fixture' &&
      event.adapter === 'core'
  )
  assert.equal(clicks.length, 1, 'Exactly one application click must be observed')
  if (!observer) {
    const last = join(output, `observed-${samples.length - 1}.png`)
    await Bun.write(join(output, 'reference.png'), Bun.file(last))
  }
  state = platform('observe')
  assert.equal(state.status, 'ready')
  result['close'] = platform('close', state)
  const exit = await Promise.race([child.exited, Bun.sleep(30_000).then(() => null)])
  assert.equal(exit, 0, 'Native application must exit cleanly')
  const report = JSON.parse(readFileSync(reportPath, 'utf8')) as {
    status: string
    nonce: string
    adapter: string
    declaredMode: string
    bunRevision: string
    executable: string
    cleanup: unknown
    input: { clicks: number; label: string }
  }
  assert.equal(report.status, 'passed')
  assert.equal(report.nonce, nonce)
  assert.equal(report.adapter, 'core')
  assert.equal(report.declaredMode, 'aot')
  assert.equal(report.bunRevision, Bun.revision)
  assert.equal(realpathSync(report.executable), app)
  assert.deepEqual(report.cleanup, {
    windows: 0,
    nodes: 0,
    callbacks: 0,
    queuedTransactions: 0,
    queuedCallbacks: 0,
    activeCallbacks: 0,
    serviceRequests: 0,
  })
  assert.equal(report.input.clicks, 1)
  assert.equal(report.input.label, INPUT_LABEL)
  Object.assign(result, { status: 'passed', exit })
} catch (error) {
  result['status'] = 'failed'
  result['error'] = error instanceof Error ? (error.stack ?? error.message) : String(error)
  throw error
} finally {
  if (child.exitCode === null) {
    try {
      const current = platform('observe')
      if (current.status === 'ready') {
        platform('close', current)
        await Promise.race([child.exited, Bun.sleep(3000)])
      }
    } catch {
      /* Preserve the original failure and terminate only the owned child. */
    }
    if (child.exitCode === null) child.kill('SIGKILL')
    await Promise.race([child.exited, Bun.sleep(5000)])
  }
  save()
}
