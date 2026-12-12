import { expect, test } from 'bun:test'
import { createHash } from 'node:crypto'
import {
  cleanupAssetsForRelease,
  embeddedCleanupAssets,
  releaseCleanupAssets,
} from '../../scripts/native/windows-cleanup-assets.ts'

test('embedded cleanup assets must be a complete unique bounded pair', async () => {
  const helper = new File(['helper'], 'bun-native-cleanup-helper-win32-x64.exe')
  const bootstrap = new File(['bootstrap'], 'bun-native-cleanup-bootstrap-win32-x64.dll')
  expect(await embeddedCleanupAssets([])).toBeUndefined()
  expect(await embeddedCleanupAssets([helper, bootstrap])).toEqual({
    helper: Buffer.from('helper'),
    bootstrap: Buffer.from('bootstrap'),
  })
  await expect(embeddedCleanupAssets([helper])).rejects.toThrow('invalid embedded cleanup assets')
  await expect(embeddedCleanupAssets([helper, helper, bootstrap])).rejects.toThrow(
    'invalid embedded cleanup assets'
  )
  await expect(embeddedCleanupAssets([new File([], helper.name), bootstrap])).rejects.toThrow(
    'invalid embedded cleanup assets'
  )
})

test('cleanup assets are bounded, release-scoped and checked against exact digests', async () => {
  const helper = Buffer.from('helper')
  const bootstrap = Buffer.from('bootstrap')
  const digest = (value: Buffer) => createHash('sha256').update(value).digest('hex')
  const sums = `${digest(helper)}  bun-native-cleanup-helper-win32-x64.exe\n${digest(bootstrap)}  bun-native-cleanup-bootstrap-win32-x64.dll\n`
  let corrupt = false
  const seen: string[] = []
  const server = Bun.serve({
    port: 0,
    fetch(request) {
      const path = new URL(request.url).pathname
      seen.push(path)
      if (path.endsWith('/SHA256SUMS')) return new Response(sums)
      if (path.endsWith('/bun-native-cleanup-helper-win32-x64.exe'))
        return new Response(corrupt ? 'changed' : helper)
      if (path.endsWith('/bun-native-cleanup-bootstrap-win32-x64.dll'))
        return new Response(bootstrap)
      return new Response('missing', { status: 404 })
    },
  })
  try {
    const assets = await releaseCleanupAssets('1.2.3', server.url.href)
    expect(assets).toEqual({ helper, bootstrap })
    expect(seen.every((path) => path.startsWith('/v1.2.3/'))).toBe(true)
    corrupt = true
    await expect(releaseCleanupAssets('1.2.3', server.url.href)).rejects.toThrow('digest mismatch')
    await expect(releaseCleanupAssets('../main', server.url.href)).rejects.toThrow(
      'invalid cleanup release version'
    )
  } finally {
    server.stop(true)
  }
})

test('release cleanup rejects an invalid version before fetching', async () => {
  await expect(cleanupAssetsForRelease('invalid')).rejects.toThrow(
    'invalid cleanup release version'
  )
})
