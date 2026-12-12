// Hosted Windows contract for a future private native cleanup helper.
// Only a caller-owned directory may be removed; external sentinels are never deletion targets.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { chmodSync, existsSync, mkdirSync, readFileSync, symlinkSync, writeFileSync } from 'node:fs'
import { isAbsolute, join, resolve, relative, toNamespacedPath } from 'node:path'

const root = process.env.BN_CLEANUP_ROOT
const helper = process.env.BN_CLEANUP_HELPER
assert(root && helper && isAbsolute(root) && isAbsolute(helper))
const base = resolve(root),
  sentinel = join(base, 'outside'),
  tests = join(base, 'targets')
assert(!existsSync(base), 'Control root must be newly owned')
mkdirSync(sentinel, { recursive: true })
mkdirSync(tests)
writeFileSync(join(sentinel, 'keep.txt'), 'keep')
const remove = (name, force) => {
  const target = join(tests, name),
    rel = relative(tests, target)
  assert(rel && !rel.startsWith('..') && !isAbsolute(rel))
  const result = spawnSync(helper, ['remove', force ? 'force' : 'strict', target], {
    encoding: 'utf8',
    timeout: 10000,
  })
  assert.equal(result.signal, null, 'helper failed to finish')
  const body = JSON.parse(result.stdout)
  assert.equal(result.status === 0, body.status === 'removed' || body.status === 'missing-ignored')
  return body
}
const frame = (path, force) => {
  const units = Buffer.from(path, 'utf16le')
  const header = Buffer.alloc(13)
  header.write('BNCLEAN1', 0, 'ascii')
  header[8] = force ? 1 : 0
  header.writeUInt32LE(units.length / 2, 9)
  return Buffer.concat([header, units])
}
const wireRemove = (name, force) => {
  const target = join(tests, name)
  const result = spawnSync(helper, ['--stdin-v1'], {
    input: frame(target, force),
    encoding: 'utf8',
    timeout: 10000,
  })
  assert.equal(result.signal, null)
  const body = JSON.parse(result.stdout)
  assert.equal(result.status === 0, body.status === 'removed' || body.status === 'missing-ignored')
  return body
}
for (const name of ['wire & literal', 'wire-東京']) {
  const target = join(tests, name)
  mkdirSync(target)
  writeFileSync(join(target, 'file'), 'owned')
  assert.equal(wireRemove(name, true).status, 'removed')
  assert.equal(existsSync(target), false)
}
assert.equal(wireRemove('wire-missing', true).status, 'missing-ignored')
assert.equal(wireRemove('wire-missing', false).code, 'ENOENT')
const request = frame(join(tests, 'invalid-wire'), true)
for (const bad of [
  Buffer.alloc(0),
  request.subarray(0, request.length - 1),
  Buffer.concat([request, Buffer.from([0])]),
  Buffer.from('invalid'),
]) {
  const result = spawnSync(helper, ['--stdin-v1'], { input: bad, encoding: 'utf8', timeout: 10000 })
  assert.equal(result.status, 2, 'malformed wire request')
  assert.equal(readFileSync(join(sentinel, 'keep.txt'), 'utf8'), 'keep')
}

for (const [name, create] of [
  ['empty', () => {}],
  [
    'nested',
    (target) => {
      mkdirSync(join(target, 'inner'))
      writeFileSync(join(target, 'inner', 'file'), 'x')
    },
  ],
  [
    'readonly',
    (target) => {
      const p = join(target, 'read-only')
      writeFileSync(p, 'x')
      chmodSync(p, 0o444)
    },
  ],
  ['junction', (target) => symlinkSync(sentinel, join(target, 'link'), 'junction')],
  ['unicode', (target) => writeFileSync(join(target, 'café-東京-🧪'), 'x')],
]) {
  const target = join(tests, name)
  mkdirSync(target)
  create(target)
  assert.equal(remove(name, true).status, 'removed', name)
  assert.equal(existsSync(target), false, name)
  assert.equal(readFileSync(join(sentinel, 'keep.txt'), 'utf8'), 'keep', name)
}
for (const name of ['root-file', 'root-readonly-file']) {
  const target = join(tests, name)
  writeFileSync(target, 'owned')
  if (name === 'root-readonly-file') chmodSync(target, 0o444)
  assert.equal(remove(name, true).status, 'removed', name)
  assert.equal(existsSync(target), false, name)
}
const invalidUnicode = join(tests, 'unpaired-surrogate')
mkdirSync(invalidUnicode)
const created = spawnSync(helper, ['fixture-unpaired', 'create', invalidUnicode], {
  encoding: 'utf8',
  timeout: 10000,
})
assert.equal(created.status, 0, 'native UTF-16 fixture creation')
assert.equal(remove('unpaired-surrogate', true).status, 'removed')
assert.equal(existsSync(invalidUnicode), false)
const rootLink = join(tests, 'root-junction')
symlinkSync(sentinel, rootLink, 'junction')
assert.equal(remove('root-junction', true).status, 'removed')
assert.equal(existsSync(rootLink), false)
assert.equal(readFileSync(join(sentinel, 'keep.txt'), 'utf8'), 'keep')
const ancestorVictim = join(sentinel, 'ancestor-victim')
mkdirSync(ancestorVictim)
writeFileSync(join(ancestorVictim, 'keep.txt'), 'outside')
symlinkSync(sentinel, join(tests, 'ancestor-junction'), 'junction')
assert.equal(remove('ancestor-junction/ancestor-victim', true).status, 'error')
assert.equal(readFileSync(join(ancestorVictim, 'keep.txt'), 'utf8'), 'outside')
const longParent = join(tests, 'long-' + 'a'.repeat(150), 'nested-' + 'b'.repeat(150))
const longTarget = join(longParent, 'target')
mkdirSync(longTarget, { recursive: true })
writeFileSync(join(longTarget, 'owned.txt'), 'owned')
const longResult = spawnSync(helper, ['--stdin-v1'], {
  input: frame(toNamespacedPath(longTarget), true),
  encoding: 'utf8',
  timeout: 10000,
})
assert.equal(longResult.status, 0, longResult.stderr)
assert.equal(JSON.parse(longResult.stdout).status, 'removed')
assert.equal(existsSync(longTarget), false)
assert.equal(remove('missing-force', true).status, 'missing-ignored')
assert.equal(remove('missing-parent/child', true).status, 'missing-ignored')
const missingParent = remove('missing-parent/child', false)
assert.equal(missingParent.status, 'error')
assert.equal(missingParent.code, 'ENOENT')
const missing = remove('missing-strict', false)
assert.equal(missing.status, 'error')
assert.equal(missing.code, 'ENOENT')
console.log(
  JSON.stringify({
    status: 'passed',
    cases: [
      'empty',
      'nested',
      'readonly',
      'junction',
      'unicode',
      'root-file',
      'root-readonly-file',
      'unpaired-surrogate',
      'root-junction',
      'ancestor-junction-refused',
      'namespaced-long-path',
      'missing-parent',
      'wire-literal',
      'wire-unicode',
      'wire-missing',
      'wire-malformed',
      'missing-force',
      'missing-strict',
    ],
  })
)
