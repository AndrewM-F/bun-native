// Compare the AOT fallback's whole-process cost with Node's in-process removal.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { cpus, release } from 'node:os'
import { isAbsolute, join } from 'node:path'
import { performance } from 'node:perf_hooks'

const root = process.env.BN_CLEANUP_PERF_ROOT
const fixture = process.env.BN_EMBEDDED_FIXTURE
assert(root && fixture && isAbsolute(root) && isAbsolute(fixture) && !existsSync(root))
mkdirSync(root)
const samples = { node: [], aotFallback: [] }
for (let trial = 0; trial < 5; trial++) {
  const order = trial % 2 ? ['aotFallback', 'node'] : ['node', 'aotFallback']
  for (const mode of order) {
    const target = join(root, `${trial}-${mode}`)
    mkdirSync(target)
    for (let index = 0; index < 32; index++) writeFileSync(join(target, `${index}.txt`), 'owned')
    const start = performance.now()
    if (mode === 'node') rmSync(target, { recursive: true })
    else {
      const result = spawnSync(fixture, [target], { encoding: 'utf8', timeout: 60_000 })
      assert.equal(result.status, 0, result.stderr)
    }
    samples[mode].push(performance.now() - start)
    assert.equal(existsSync(target), false)
  }
}
console.log(
  JSON.stringify({
    scope:
      'five alternating warm samples of 32 small files; AOT includes Bun, PowerShell and native helper startup; Node is in-process',
    node: process.version,
    os: release(),
    cpu: cpus()[0]?.model,
    samplesMs: samples,
  })
)
