// Owned control: a parent deletes an exited copied executable using only unlink
// and non-recursive rmdir. No system or pre-existing file is a deletion target.
import { copyFileSync, existsSync, mkdirSync, rmdirSync, unlinkSync } from 'node:fs'
import { rmdir, unlink } from 'node:fs/promises'
import { spawnSync } from 'node:child_process'
import { isAbsolute, join } from 'node:path'
const root = process.env.BN_REFS_STAGE_ROOT
if (!root || !isAbsolute(root) || existsSync(root))
  throw new Error('Expected a new absolute owned directory')
mkdirSync(root)
const results = []
for (const mode of ['sync', 'async']) {
  const dir = join(root, mode),
    exe = join(dir, 'owned-helper.exe')
  mkdirSync(dir)
  copyFileSync(process.execPath, exe)
  const child = spawnSync(exe, ['--version'], { encoding: 'utf8', timeout: 10000 })
  if (child.error || child.status !== 0 || child.signal || !child.stdout.trim())
    throw new Error('Copied helper did not run and exit')
  let unlinkError = null,
    rmdirError = null
  try {
    if (mode === 'sync') unlinkSync(exe)
    else await unlink(exe)
  } catch (e) {
    unlinkError = { code: e.code, message: e.message }
  }
  try {
    if (mode === 'sync') rmdirSync(dir)
    else await rmdir(dir)
  } catch (e) {
    rmdirError = { code: e.code, message: e.message }
  }
  results.push({
    mode,
    childExit: child.status,
    unlinkError,
    rmdirError,
    fileRemains: existsSync(exe),
    directoryRemains: existsSync(dir),
  })
}
console.log(JSON.stringify({ runtime: process.versions.bun ?? process.version, results }, null, 2))
if (results.some((r) => r.unlinkError || r.rmdirError || r.fileRemains || r.directoryRemains))
  process.exitCode = 1
