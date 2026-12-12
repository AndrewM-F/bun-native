import { expect, test } from 'bun:test'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { recordLoad } from '../../benchmarks/comparison/load-evidence.ts'

test('pre-launch load observations survive an interrupted comparison', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'benchmark-load-'))
  try {
    const path = join(directory, 'load-before-launch.jsonl')
    const module = resolve(import.meta.dir, '../../benchmarks/comparison/load-evidence.ts')
    const script = `
      import { recordLoad } from ${JSON.stringify(module)}
      const observations = {}
      recordLoad(${JSON.stringify(path)}, observations, 'core-aot-1', () => '{ 1.2 3.4 5.6 }')
      recordLoad(${JSON.stringify(path)}, observations, 'react-development-1', () => 'unavailable')
      if (Object.keys(observations).length !== 2) process.exit(1)
      process.exit(9)
    `
    const child = Bun.spawn([process.execPath, '-e', script], { stderr: 'pipe' })
    const [exit, stderr] = await Promise.all([child.exited, new Response(child.stderr).text()])
    expect(stderr).toBe('')
    expect(exit).toBe(9)
    const records = readFileSync(path, 'utf8')
      .trimEnd()
      .split('\n')
      .map((line) => JSON.parse(line))
    expect(records).toEqual([
      { name: 'core-aot-1', load: '{ 1.2 3.4 5.6 }' },
      { name: 'react-development-1', load: 'unavailable' },
    ])
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})

test('a missing evidence directory fails before the observation is accepted', () => {
  const directory = mkdtempSync(join(tmpdir(), 'benchmark-load-'))
  try {
    const observations: Record<string, string> = {}
    expect(() =>
      recordLoad(join(directory, 'missing', 'load.jsonl'), observations, 'trial', () => '1')
    ).toThrow()
    expect(observations).toEqual({})
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})
