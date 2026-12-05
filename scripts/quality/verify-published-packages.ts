import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'

const registry = 'https://registry.npmjs.org'
const packageName = /^@bun-native\/[a-z][a-z0-9-]*$/
const packageVersion = /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/

/** Read a bounded public response; a successful metadata lookup alone is not an install. */
async function bytes(response: Response, limit: number): Promise<Buffer> {
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  const length = response.headers.get('content-length')
  if (length && Number(length) > limit) throw new Error('Response exceeds size limit')
  if (!response.body) throw new Error('Response has no body')
  const reader = response.body.getReader()
  const chunks: Uint8Array[] = []
  let size = 0
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > limit) throw new Error('Response exceeds size limit')
      chunks.push(value)
    }
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
  return Buffer.concat(chunks, size)
}

/** Check the exact version and download the tarball an npm consumer would receive. */
export async function verifyPublished(
  name: string,
  version: string,
  fetcher: typeof fetch = fetch
): Promise<void> {
  if (!packageName.test(name) || !packageVersion.test(version))
    throw new Error('Invalid package identity')
  const url = `${registry}/${name.replaceAll('/', '%2f')}/${encodeURIComponent(version)}`
  const options: RequestInit = {
    headers: { 'cache-control': 'no-cache' },
    redirect: 'error',
    signal: AbortSignal.timeout(5_000),
  }
  const metadata = JSON.parse((await bytes(await fetcher(url, options), 1_048_576)).toString()) as {
    name?: unknown
    version?: unknown
    dist?: { tarball?: unknown; integrity?: unknown }
  }
  if (metadata.name !== name || metadata.version !== version)
    throw new Error('Registry returned a different package identity')
  const tarball = metadata.dist?.tarball
  const integrity = metadata.dist?.integrity
  const short = name.slice('@bun-native/'.length)
  if (tarball !== `${registry}/@bun-native/${short}/-/${short}-${version}.tgz`)
    throw new Error('Registry returned an unexpected tarball URL')
  if (typeof integrity !== 'string' || !/^sha512-[A-Za-z0-9+/]{86}==$/.test(integrity))
    throw new Error('Registry returned invalid SHA-512 integrity')
  const archive = await bytes(await fetcher(tarball, options), 16 * 1_048_576)
  const actual = `sha512-${createHash('sha512').update(archive).digest('base64')}`
  if (actual !== integrity) throw new Error('Downloaded tarball integrity mismatch')
}

/** Retry temporary registry propagation failures without hiding a persistent failure. */
export async function verifyWithRetry(
  name: string,
  version: string,
  check: typeof verifyPublished = verifyPublished,
  sleep: (ms: number) => Promise<unknown> = Bun.sleep,
  attempts = 60
): Promise<void> {
  if (!Number.isSafeInteger(attempts) || attempts < 1) throw new Error('Invalid attempt count')
  for (let attempt = 1; ; attempt += 1) {
    try {
      await check(name, version)
      return
    } catch (error) {
      if (attempt >= attempts) throw new Error(`${name}@${version}: ${String(error)}`)
      await sleep(10_000)
    }
  }
}

export function registryPackages(directory: string): Array<{ name: string; version: string }> {
  if (!isAbsolute(directory)) throw new Error('Registry directory must be absolute')
  const shorts = readFileSync(join(directory, 'publish-order.txt'), 'utf8')
    .split('\n')
    .filter(Boolean)
  if (shorts.length === 0 || new Set(shorts).size !== shorts.length)
    throw new Error('Invalid publish order')
  return shorts.map((short) => {
    if (!/^[a-z][a-z0-9-]*$/.test(short)) throw new Error('Invalid package directory')
    const data = JSON.parse(readFileSync(join(directory, short, 'package.json'), 'utf8')) as {
      name?: unknown
      version?: unknown
    }
    if (data.name !== `@bun-native/${short}` || typeof data.version !== 'string')
      throw new Error(`Invalid package manifest: ${short}`)
    return { name: data.name, version: data.version }
  })
}

export async function verifyPackages(
  packages: Array<{ name: string; version: string }>,
  check: typeof verifyWithRetry = verifyWithRetry
): Promise<void> {
  await Promise.all(
    packages.map(async ({ name, version }) => {
      await check(name, version)
      console.log(`Verified public tarball: ${name}@${version}`)
    })
  )
}

if (import.meta.main) {
  try {
    if (process.argv.length !== 4 || process.argv[2] !== '--registry-directory')
      throw new Error('Expected --registry-directory /absolute/path')
    const packages = registryPackages(process.argv[3]!)
    await verifyPackages(packages)
  } catch (error) {
    console.error(error instanceof Error ? error.message : error)
    process.exitCode = 1
  }
}
