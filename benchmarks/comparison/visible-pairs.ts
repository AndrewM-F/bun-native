/** Run fresh-process, alternating visible-input trials; retain every result. */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'
import { parseArgs } from 'node:util'
import { visiblePairOrder, visiblePairSummary, type VisiblePair } from './visible-pair-stats.ts'

const { values } = parseArgs({
  options: {
    output: { type: 'string' },
    app: { type: 'string' },
    host: { type: 'string' },
    launcher: { type: 'string' },
    helper: { type: 'string' },
    platform: { type: 'string' },
    accessibility: { type: 'string' },
    'native-reference': { type: 'string' },
    'electrobun-reference': { type: 'string' },
    pairs: { type: 'string', default: '12' },
  },
  strict: true,
})
const paths = [
  values.output,
  values.app,
  values.host,
  values.launcher,
  values.helper,
  values.platform,
  values.accessibility,
  values['native-reference'],
  values['electrobun-reference'],
]
if (process.platform !== 'darwin' || paths.some((path) => !path || !isAbsolute(path)))
  throw new Error('Expected macOS and absolute input paths')
const count = Number(values.pairs)
if (!Number.isSafeInteger(count) || count < 4 || count > 50 || count % 2)
  throw new Error('Expected an even pair count between 4 and 50')
const output = values.output!
if (existsSync(output)) throw new Error('Output already exists')
mkdirSync(output, { recursive: true })
const attempts: {
  pair: number
  system: string
  output: string
  exit: number | null
  timing?: number
  error?: string
}[] = []
const report = () =>
  writeFileSync(
    join(output, 'pairs.json'),
    JSON.stringify(
      {
        status:
          attempts.length === count * 2 &&
          attempts.every((a) => a.exit === 0 && a.timing !== undefined)
            ? 'passed'
            : 'incomplete-or-failed',
        timingScope:
          'Click-helper start to completed owned-window capture and decode; includes observer overhead and is not physical presentation',
        attempts,
      },
      null,
      2
    ) + '\n'
  )
for (let pair = 0; pair < count; pair++) {
  for (const system of visiblePairOrder(pair)) {
    const prefix = `${String(pair + 1).padStart(2, '0')}-${system}`
    const dir = join(output, prefix)
    const args =
      system === 'native'
        ? [
            'benchmarks/comparison/macos-native-input.ts',
            '--app',
            values.app!,
            '--host',
            values.host!,
            '--platform',
            values.platform!,
            '--output',
            dir,
            '--reference',
            values['native-reference']!,
          ]
        : [
            'benchmarks/electrobun/visible-preflight.ts',
            '--launcher',
            values.launcher!,
            '--helper',
            values.helper!,
            '--platform',
            values.platform!,
            '--accessibility',
            values.accessibility!,
            '--output',
            dir,
            '--reference',
            values['electrobun-reference']!,
            '--trial',
          ]
    const attempt: (typeof attempts)[number] = { pair, system, output: prefix, exit: null }
    attempts.push(attempt)
    report()
    try {
      const child = Bun.spawn([process.execPath, ...args], {
        stdout: Bun.file(join(output, `${prefix}.stdout.log`)),
        stderr: Bun.file(join(output, `${prefix}.stderr.log`)),
      })
      const exit = await child.exited
      attempt.exit = exit
      const result = JSON.parse(
        readFileSync(join(dir, system === 'native' ? 'result.json' : 'preflight.json'), 'utf8')
      ) as { status?: unknown; commandStartToObservedMs?: unknown }
      if (
        exit !== 0 ||
        result.status !== 'passed' ||
        typeof result.commandStartToObservedMs !== 'number' ||
        !Number.isFinite(result.commandStartToObservedMs) ||
        result.commandStartToObservedMs <= 0
      )
        throw new Error('Trial did not pass with a valid observation time')
      attempt.timing = result.commandStartToObservedMs
    } catch (error) {
      attempt.error = error instanceof Error ? error.message : String(error)
    }
    report()
  }
}
const complete =
  attempts.length === count * 2 && attempts.every((a) => a.exit === 0 && a.timing !== undefined)
if (!complete) throw new Error('One or more trials failed; all attempts are retained')
const pairs: VisiblePair[] = Array.from({ length: count }, (_, pair) => ({
  native: attempts.find((a) => a.pair === pair && a.system === 'native')!.timing!,
  electrobun: attempts.find((a) => a.pair === pair && a.system === 'electrobun')!.timing!,
}))
writeFileSync(
  join(output, 'summary.json'),
  JSON.stringify(visiblePairSummary(pairs), null, 2) + '\n'
)
