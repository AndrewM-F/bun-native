// Compare a plain AppKit destination with the same independent drag source.
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { DragSource } from './drag-source.ts'

const [targetPath, sourcePath, output, countText = '120'] = process.argv.slice(2)
if (!targetPath || !sourcePath || !output || process.platform !== 'darwin')
  throw new Error('Expected macOS target, source and output paths')
const trials = Number(countText)
if (!Number.isInteger(trials) || trials < 2 || trials > 120 || trials % 2)
  throw new Error('Expected an even trial count between 2 and 120')
const directory = await mkdtemp(join(tmpdir(), 'bun-native-drag-control-'))
const target = Bun.spawn([targetPath], { stdout: 'pipe', stderr: 'inherit' })
const source = new DragSource(sourcePath)
const reader = target.stdout.pipeThrough(new TextDecoderStream()).getReader()
let buffer = ''
let ready = false
let entries = 0
const pump = (async () => {
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += value
    for (;;) {
      const end = buffer.indexOf('\n')
      if (end < 0) break
      const line = buffer.slice(0, end)
      buffer = buffer.slice(end + 1)
      if (line === 'ready') ready = true
      else if (line === 'entered') entries++
      else throw new Error('unexpected target output')
    }
  }
})()
const wait = async (predicate: () => boolean, ms: number) => {
  const deadline = performance.now() + ms
  while (!predicate() && performance.now() < deadline) await Bun.sleep(10)
  return predicate()
}
const results: unknown[] = []
try {
  if (!(await wait(() => ready, 10_000))) throw new Error('AppKit target did not start')
  await source.find('Bun Native AppKit Drag Control', 560, 380)
  const files = Array.from({ length: 65 }, (_, index) => join(directory, `${index}.txt`))
  await Promise.all(files.map((path) => writeFile(path, 'x')))
  for (let trial = 0; trial < trials; trial++) {
    const count = trial % 2 === 0 ? 1 : 65
    await source.offerFiles(files.slice(0, count))
    const before = entries
    const started = performance.now()
    const sourceEntry = await source.enter(130, 150)
    if (sourceEntry['legacyFilenames'] !== count) throw new Error('Incorrect file offer')
    const entered = await wait(() => entries > before, 3_000)
    const initialMs = entered ? performance.now() - started : null
    let diagnosticMove: unknown = null
    let afterMove = false
    if (!entered) {
      diagnosticMove = await source.move(130, 150)
      afterMove = await wait(() => entries > before, 3_000)
    }
    const drop = await source.drop()
    results.push({ trial, count, sourceEntry, entered, initialMs, diagnosticMove, afterMove, drop })
  }
} finally {
  await writeFile(output, JSON.stringify({ results }, null, 2))
  await source.close().catch(() => {})
  target.kill()
  await target.exited
  await pump
  await rm(directory, { recursive: true, force: true })
}
if (results.length !== trials) throw new Error('AppKit control did not complete all trials')
