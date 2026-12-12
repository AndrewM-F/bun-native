// Prototype transport exercised by the native Windows contract, not a public API.
import { randomUUID } from 'node:crypto'
import { dirname, join, win32 } from 'node:path'

export function cleanupRequest(target: string, force: boolean): Buffer {
  const root = win32.parse(target).root
  if (
    !win32.isAbsolute(target) ||
    root === '\\' ||
    win32.resolve(target).toLowerCase() === root.toLowerCase() ||
    target.includes('\0') ||
    target.length > 32_767
  )
    throw new Error('invalid cleanup target')
  const header = Buffer.alloc(13)
  header.write('BNCLEAN1', 0, 'ascii')
  header[8] = force ? 1 : 0
  header.writeUInt32LE(target.length, 9)
  return Buffer.concat([header, Buffer.from(target, 'utf16le')])
}

export function cleanupResult(status: number, output: string, force: boolean): void {
  let result: unknown
  try {
    result = JSON.parse(output)
  } catch {
    throw new Error('invalid cleanup result')
  }
  if (!result || typeof result !== 'object' || Array.isArray(result))
    throw new Error('invalid cleanup result')
  const record = result as Record<string, unknown>
  if (
    status === 0 &&
    (record['status'] === 'removed' || (force && record['status'] === 'missing-ignored'))
  )
    return
  if (
    status === 1 &&
    record['status'] === 'error' &&
    ['ENOENT', 'EBUSY', 'EACCES', 'UNKNOWN'].includes(String(record['code']))
  ) {
    const error = new Error('native cleanup failed') as NodeJS.ErrnoException
    error.code = String(record['code'])
    throw error
  }
  throw new Error('invalid cleanup result')
}

export function reportCleanup(
  status: number,
  output: string,
  errors: string,
  force: boolean
): void {
  try {
    cleanupResult(status, output, force)
  } catch (error) {
    if (errors && !(error instanceof Error && 'code' in error))
      throw new Error(`cleanup bootstrap failed: ${errors}`, { cause: error })
    throw error
  }
}

const script = String.raw`
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$assembly = [Reflection.Assembly]::Load([Convert]::FromBase64String($payload.assembly))
$type = $assembly.GetType('CleanupBootstrap', $true)
$args = [object[]]::new(4)
$args[0] = [string]$payload.staged
$args[1] = [Convert]::FromBase64String($payload.helper)
$args[2] = [string]$payload.digest
$args[3] = [Convert]::FromBase64String($payload.request)
$result = $type.GetMethod('Run').Invoke($null, $args)
exit [int]$result
`

async function bounded(stream: ReadableStream<Uint8Array>, limit: number): Promise<string> {
  const reader = stream.getReader()
  const chunks: Uint8Array[] = []
  let length = 0
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      length += value.length
      if (length > limit) throw new Error('cleanup output exceeded bound')
      chunks.push(value)
    }
  } finally {
    reader.releaseLock()
  }
  return Buffer.concat(chunks).toString('utf8')
}

export async function cleanupOwnedTree(
  target: string,
  force: boolean,
  helper: Buffer,
  bootstrap: Buffer
): Promise<void> {
  const request = cleanupRequest(target, force)
  if (
    !helper.length ||
    helper.length > 8 * 1024 * 1024 ||
    !bootstrap.length ||
    bootstrap.length > 1024 * 1024
  )
    throw new Error('invalid cleanup assets')
  const systemRoot = process.env['SystemRoot']
  if (!systemRoot || !win32.isAbsolute(systemRoot)) throw new Error('SystemRoot unavailable')
  const staged = join(dirname(target), `cleanup-${randomUUID()}.exe`)
  const powershell = join(systemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
  const child = Bun.spawn(
    [
      powershell,
      '-NoProfile',
      '-NonInteractive',
      '-EncodedCommand',
      Buffer.from(script, 'utf16le').toString('base64'),
    ],
    { stdin: 'pipe', stdout: 'pipe', stderr: 'pipe' }
  )
  const timeout = setTimeout(() => child.kill(), 35_000)
  try {
    child.stdin.write(
      JSON.stringify({
        assembly: bootstrap.toString('base64'),
        helper: helper.toString('base64'),
        digest: new Bun.CryptoHasher('sha256').update(helper).digest('hex'),
        request: request.toString('base64'),
        staged,
      })
    )
    child.stdin.end()
    const [status, output, errors] = await Promise.all([
      child.exited,
      bounded(child.stdout, 8192),
      bounded(child.stderr, 8192),
    ])
    reportCleanup(status, output, errors, force)
    if (await Bun.file(staged).exists()) throw new Error('staged helper remains')
  } finally {
    clearTimeout(timeout)
    child.kill()
  }
}
