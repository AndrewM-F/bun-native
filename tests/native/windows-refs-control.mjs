// Compare unmodified and experimental Bun deletion on an owned temporary tree.
import {
  chmodSync,
  existsSync,
  mkdirSync,
  readFileSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs'
import { rm } from 'node:fs/promises'
import { isAbsolute, join } from 'node:path'

const root = process.env.BN_REFS_ROOT
if (!root || !isAbsolute(root)) throw new Error('Expected an absolute private control directory')
mkdirSync(root, { recursive: true })
const results = []
for (const method of ['async', 'sync']) {
  for (const shape of ['empty', 'file', 'nested', 'readonly', 'junction', 'missing']) {
    for (let iteration = 0; iteration < 5; iteration++) {
      const target = join(root, `${method}-${shape}-${iteration}`)
      const sentinel = join(root, `sentinel-${method}-${iteration}`)
      if (shape !== 'missing') mkdirSync(target)
      if (shape === 'file' || shape === 'readonly') {
        const file = join(target, 'file.txt')
        writeFileSync(file, 'control')
        if (shape === 'readonly') chmodSync(file, 0o444)
      }
      if (shape === 'nested') {
        mkdirSync(join(target, 'inner'))
        writeFileSync(join(target, 'inner', 'file.txt'), 'control')
      }
      if (shape === 'junction') {
        mkdirSync(sentinel)
        writeFileSync(join(sentinel, 'preserve.txt'), 'untouched')
        symlinkSync(sentinel, join(target, 'link'), 'junction')
      }
      let error = null
      try {
        if (method === 'async') await rm(target, { recursive: true, force: true })
        else rmSync(target, { recursive: true, force: true })
      } catch (cause) {
        error = { code: cause.code, message: cause.message }
      }
      const sentinelIntact =
        shape !== 'junction' ||
        (existsSync(join(sentinel, 'preserve.txt')) &&
          readFileSync(join(sentinel, 'preserve.txt'), 'utf8') === 'untouched')
      results.push({
        method,
        shape,
        iteration,
        target,
        sentinel,
        error,
        remains: existsSync(target),
        sentinelIntact,
      })
    }
  }
}
console.log(
  JSON.stringify(
    { bun: process.versions.bun ?? null, node: process.version, root, results },
    null,
    2
  )
)
if (results.some((result) => result.error || result.remains || !result.sentinelIntact))
  process.exitCode = 1
