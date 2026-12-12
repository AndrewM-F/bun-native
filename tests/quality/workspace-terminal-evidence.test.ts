import { expect, test } from 'bun:test'
import { appendFileSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { latestFrame } from '../native/workspace-terminal-evidence.ts'

test('terminal evidence ignores an unfinished append while rejecting malformed complete records', () => {
  const directory = mkdtempSync(join(tmpdir(), 'bun-native-terminal-evidence-'))
  const log = join(directory, 'native.jsonl')
  const nonce = 'fixture-nonce'
  const rendered = JSON.stringify({
    nonce,
    stage: 'native-paint',
    type: 'rendered',
    tree_revision: 4,
    nodes: [{ node_id: 1, element: { kind: 'text', text: 'ready' }, children: [] }],
  })
  const layout = JSON.stringify({
    nonce,
    stage: 'native-paint',
    type: 'layout',
    layout: { status: 'complete', viewport: [100, 100], scale_factor: 1, nodes: [] },
  })
  try {
    writeFileSync(log, `${rendered}\n${layout}\n{"nonce":"fixture`)
    expect(latestFrame(log, nonce)?.revision).toBe(4)
    appendFileSync(
      log,
      '-nonce","stage":"native-paint","type":"rendered","tree_revision":5,"nodes":[]}'
    )
    expect(latestFrame(log, nonce)?.revision).toBe(4)
    appendFileSync(log, '\n')
    expect(latestFrame(log, nonce)?.revision).toBe(5)
    appendFileSync(log, '{invalid}\n')
    expect(() => latestFrame(log, nonce)).toThrow()
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
})
