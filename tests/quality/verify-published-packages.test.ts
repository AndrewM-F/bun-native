import { describe, expect, test } from 'bun:test'
import { createHash } from 'node:crypto'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import {
  registryPackages,
  verifyPackages,
  verifyPublished,
  verifyWithRetry,
} from '../../scripts/quality/verify-published-packages.ts'

const name = '@bun-native/cli'
const version = '0.37.16'
const archive = Buffer.from('verified test tarball bytes')
const integrity = `sha512-${createHash('sha512').update(archive).digest('base64')}`
const tarball = 'https://registry.npmjs.org/@bun-native/cli/-/cli-0.37.16.tgz'

function registry(
  options: {
    archiveStatus?: number
    archiveBytes?: Uint8Array
    archiveLength?: string
    tarballUrl?: string
    metadataName?: string
  } = {}
): typeof fetch {
  return (async (input: string | URL | Request) => {
    if (String(input) === tarball)
      return new Response(options.archiveBytes ?? archive, {
        status: options.archiveStatus ?? 200,
        ...(options.archiveLength ? { headers: { 'content-length': options.archiveLength } } : {}),
      })
    return Response.json({
      name: options.metadataName ?? name,
      version,
      dist: { tarball: options.tarballUrl ?? tarball, integrity },
    })
  }) as typeof fetch
}

describe('public npm package verification', () => {
  test('loads only valid, unique release package manifests', () => {
    const root = mkdtempSync(join(tmpdir(), 'bun-native-registry-'))
    try {
      mkdirSync(join(root, 'cli'))
      writeFileSync(join(root, 'cli', 'package.json'), JSON.stringify({ name, version }))
      writeFileSync(join(root, 'publish-order.txt'), 'cli\n')
      expect(registryPackages(root)).toEqual([{ name, version }])
      expect(() => registryPackages('relative')).toThrow('absolute')
      writeFileSync(join(root, 'publish-order.txt'), 'cli\ncli\n')
      expect(() => registryPackages(root)).toThrow('publish order')
      writeFileSync(join(root, 'publish-order.txt'), '../other\n')
      expect(() => registryPackages(root)).toThrow('package directory')
      writeFileSync(join(root, 'publish-order.txt'), 'cli\n')
      writeFileSync(join(root, 'cli', 'package.json'), JSON.stringify({ name: '@bun-native/core' }))
      expect(() => registryPackages(root)).toThrow('manifest')
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })

  test('downloads the exact archive and verifies its SHA-512', async () => {
    await verifyPublished(name, version, registry())
  })

  test('a closed response whose cancellation fails still verifies its bytes', async () => {
    let reads = 0
    const fetcher = (async (input: string | URL | Request) => {
      if (String(input) !== tarball) return registry()(input)
      return {
        ok: true,
        headers: new Headers(),
        body: {
          getReader: () => ({
            read: async () => (reads++ === 0 ? { done: false, value: archive } : { done: true }),
            cancel: async () => {
              throw new Error('already closed')
            },
            releaseLock: () => {},
          }),
        },
      } as unknown as Response
    }) as typeof fetch
    await verifyPublished(name, version, fetcher)
  })

  test('verifies every package and propagates failures', async () => {
    const seen: string[] = []
    await verifyPackages([{ name, version }], async (packageName) => void seen.push(packageName))
    expect(seen).toEqual([name])
    await expect(
      verifyPackages([{ name, version }], async () => {
        throw new Error('missing archive')
      })
    ).rejects.toThrow('missing archive')
  })

  test('rejects metadata success when the archive is absent or altered', async () => {
    await expect(verifyPublished(name, version, registry({ archiveStatus: 404 }))).rejects.toThrow(
      'HTTP 404'
    )
    await expect(
      verifyPublished(name, version, registry({ archiveBytes: Buffer.from('different') }))
    ).rejects.toThrow('integrity mismatch')
    await expect(
      verifyPublished(name, version, registry({ archiveLength: '16777217' }))
    ).rejects.toThrow('size limit')
  })

  test('rejects an unrelated identity or external archive URL', async () => {
    await expect(
      verifyPublished(name, version, registry({ metadataName: '@bun-native/core' }))
    ).rejects.toThrow('different package identity')
    await expect(
      verifyPublished(name, version, registry({ tarballUrl: 'https://example.com/package.tgz' }))
    ).rejects.toThrow('unexpected tarball URL')
  })

  test('retries transient failures and reports a persistent one', async () => {
    let calls = 0
    const check: typeof verifyPublished = async () => {
      calls += 1
      if (calls < 3) throw new Error('HTTP 404')
    }
    let sleeps = 0
    await verifyWithRetry(name, version, check, async () => void (sleeps += 1), 3)
    expect([calls, sleeps]).toEqual([3, 2])
    await expect(
      verifyWithRetry(
        name,
        version,
        async () => {
          throw new Error('HTTP 404')
        },
        async () => {},
        2
      )
    ).rejects.toThrow('@bun-native/cli@0.37.16')
  })
})
