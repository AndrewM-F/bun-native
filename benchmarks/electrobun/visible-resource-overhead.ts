/** Randomized same-binary visible-input controls for sampler overhead. */
import assert from 'node:assert/strict'
import { randomInt } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { dirname, isAbsolute, join, relative } from 'node:path'
import { parseArgs } from 'node:util'
import { bootstrapMedian, describe } from '../comparison/stats.ts'
import { resourceTrials } from './visible-resource-plan.ts'

const { values } = parseArgs({
  options: {
    app: { type: 'string' },
    'native-app': { type: 'string' },
    'native-host': { type: 'string' },
    output: { type: 'string' },
    helper: { type: 'string' },
    ocr: { type: 'string' },
    'resource-helper': { type: 'string' },
    pairs: { type: 'string', default: '4' },
  },
  strict: true,
})
assert(
  process.platform === 'darwin' && process.env['GITHUB_ACTIONS'] === 'true',
  'Hosted macOS only'
)
const temp = realpathSync(process.env['RUNNER_TEMP'] ?? '')
function owned(value: string | undefined, exists = true) {
  assert(value && isAbsolute(value), 'Absolute path required')
  const path = exists
    ? realpathSync(value)
    : join(realpathSync(dirname(value)), value.split('/').at(-1)!)
  const part = relative(temp, path)
  assert(part && !part.startsWith('..') && !isAbsolute(part), 'Path must be inside RUNNER_TEMP')
  return path
}
const app = owned(values.app),
  nativeApp = owned(values['native-app']),
  nativeHost = owned(values['native-host'])
const helper = owned(values.helper),
  ocr = owned(values.ocr),
  resourceHelper = owned(values['resource-helper'])
const output = owned(values.output, false)
assert(!existsSync(output), 'Output already exists')
const pairs = Number(values.pairs)
const plan = resourceTrials(pairs, (upper) => randomInt(upper))
mkdirSync(output)
writeFileSync(join(output, 'plan.json'), JSON.stringify(plan, null, 2) + '\n')
const observations: {
  trial: (typeof plan)[number]
  directory: string
  exitCode: number
  result: Record<string, unknown> | undefined
}[] = []
const fingerprints = new Map<string, string>()
let viewport: string | undefined
let failure: string | undefined
try {
  for (const [index, trial] of plan.entries()) {
    const directory = `${String(index + 1).padStart(3, '0')}-${trial.variant}-${trial.sampled ? 'sampled' : 'unsampled'}`
    const path = join(output, directory)
    const args =
      trial.variant === 'reference'
        ? ['--app', app]
        : ['--native-app', nativeApp, '--native-host', nativeHost]
    const child = Bun.spawn(
      [
        process.execPath,
        'benchmarks/electrobun/visible-smoke-macos.ts',
        ...args,
        '--output',
        path,
        '--helper',
        helper,
        '--ocr',
        ocr,
        ...(trial.sampled ? ['--resource-helper', resourceHelper] : ['--resource-control-idle']),
      ],
      {
        stdout: Bun.file(join(output, `${directory}.stdout.log`)),
        stderr: Bun.file(join(output, `${directory}.stderr.log`)),
      }
    )
    const exitCode = await child.exited
    const resultPath = join(path, 'result.json')
    const result = existsSync(resultPath)
      ? (JSON.parse(readFileSync(resultPath, 'utf8')) as Record<string, unknown>)
      : undefined
    observations.push({ trial, directory, exitCode, result })
    writeFileSync(join(output, 'observations.json'), JSON.stringify(observations, null, 2) + '\n')
    assert.equal(exitCode, 0, `${directory} failed; evidence retained`)
    assert.equal(result?.['status'], 'passed')
    if (trial.sampled)
      assert.equal(
        (result['resource'] as Record<string, unknown>)?.['status'],
        'observed',
        'Sampler evidence incomplete'
      )
    else assert.equal(result['resource'], undefined)
    const fingerprint = JSON.stringify(result['artifacts'])
    const previous = fingerprints.get(trial.variant)
    if (previous) assert.equal(fingerprint, previous, `${trial.variant} binaries changed`)
    else fingerprints.set(trial.variant, fingerprint)
    const currentViewport = JSON.stringify(result['viewport'])
    if (viewport) assert.equal(currentViewport, viewport, 'Viewport changed')
    else viewport = currentViewport
    const elapsed = result['commandToDisplayCaptureObservedMs']
    assert(typeof elapsed === 'number' && Number.isFinite(elapsed) && elapsed > 0)
    const window = result['commandToChangedCaptureWindowMs'] as Record<string, unknown>
    assert(window && typeof window['start'] === 'number' && typeof window['end'] === 'number')
    assert(
      Number.isFinite(window['start']) &&
        Number.isFinite(window['end']) &&
        window['start'] >= 0 &&
        window['start'] <= window['end'] &&
        window['end'] <= elapsed
    )
  }
} catch (error) {
  failure = error instanceof Error ? error.message : String(error)
}
const summaries: Record<string, unknown> = {}
if (!failure) {
  for (const variant of ['reference', 'native'] as const) {
    for (const metric of ['captureCompleted', 'fullyVerified'] as const) {
      const value = (result: Record<string, unknown>) =>
        metric === 'fullyVerified'
          ? Number(result['commandToDisplayCaptureObservedMs'])
          : Number((result['commandToChangedCaptureWindowMs'] as Record<string, unknown>)['end'])
      const differences = Array.from({ length: pairs }, (_, pair) => {
        const items = observations.filter(
          (o) => o.trial.variant === variant && o.trial.pair === pair
        )
        assert.equal(items.length, 2)
        return (
          value(items.find((o) => o.trial.sampled)!.result!) -
          value(items.find((o) => !o.trial.sampled)!.result!)
        )
      })
      summaries[`${variant}-${metric}-sampledMinusUnsampledMs`] = {
        raw: differences,
        distribution: describe(differences),
        interval: bootstrapMedian(differences),
      }
    }
  }
}
writeFileSync(
  join(output, 'summary.json'),
  JSON.stringify(
    {
      status: failure ? 'failed' : 'passed',
      failure,
      planned: plan.length,
      completed: observations.length,
      summaries,
      scope:
        'Randomized paired hosted-VM controls, descriptive only. Timing is capture/verification, not physical presentation. Peak is sampled summed RSS: peaks can be missed and shared pages double-counted; short-lived children and WebKit XPC helpers may be missed.',
    },
    null,
    2
  ) + '\n'
)
if (failure) throw new Error(failure)
