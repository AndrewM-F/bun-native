import { sha256 } from './artifact.ts'
import { checksumFor, downloadReleaseAsset } from './host-download.ts'

const releases = 'https://github.com/AndrewM-F/bun-native/releases/download'
export const helperName = 'bun-native-cleanup-helper-win32-x64.exe'
export const bootstrapName = 'bun-native-cleanup-bootstrap-win32-x64.dll'

/** Embedded files are part of the compiled executable and must occur as a complete pair. */
export async function embeddedCleanupAssets(
  files: readonly Blob[] = Bun.embeddedFiles
): Promise<{ helper: Buffer; bootstrap: Buffer } | undefined> {
  const helper = files.filter((file) => (file as File).name === helperName)
  const bootstrap = files.filter((file) => (file as File).name === bootstrapName)
  if (!helper.length && !bootstrap.length) return undefined
  if (
    helper.length !== 1 ||
    bootstrap.length !== 1 ||
    !helper[0]!.size ||
    helper[0]!.size > 8 * 1024 * 1024 ||
    !bootstrap[0]!.size ||
    bootstrap[0]!.size > 1024 * 1024
  )
    throw new Error('invalid embedded cleanup assets')
  return {
    helper: Buffer.from(await helper[0]!.arrayBuffer()),
    bootstrap: Buffer.from(await bootstrap[0]!.arrayBuffer()),
  }
}

/** Fetch only the matching release's bounded, checksum-verified Windows binaries. */
export async function releaseCleanupAssets(
  version: string,
  baseUrl = releases
): Promise<{ helper: Buffer; bootstrap: Buffer }> {
  if (!/^\d+\.\d+\.\d+$/.test(version)) throw new Error('invalid cleanup release version')
  const base = `${baseUrl.replace(/\/+$/, '')}/v${version}`
  const timeout = 60_000
  const sums = new TextDecoder().decode(
    await downloadReleaseAsset(`${base}/SHA256SUMS`, 64 * 1024, timeout)
  )
  const expectedHelper = checksumFor(sums, helperName)
  const expectedBootstrap = checksumFor(sums, bootstrapName)
  const [helper, bootstrap] = await Promise.all([
    downloadReleaseAsset(`${base}/${helperName}`, 8 * 1024 * 1024, timeout),
    downloadReleaseAsset(`${base}/${bootstrapName}`, 1024 * 1024, timeout),
  ])
  if (!helper.length || sha256(helper) !== expectedHelper)
    throw new Error('cleanup helper digest mismatch')
  if (!bootstrap.length || sha256(bootstrap) !== expectedBootstrap)
    throw new Error('cleanup bootstrap digest mismatch')
  return { helper: Buffer.from(helper), bootstrap: Buffer.from(bootstrap) }
}

export async function cleanupAssetsForRelease(
  version: string
): Promise<{ helper: Buffer; bootstrap: Buffer }> {
  return (await embeddedCleanupAssets()) ?? releaseCleanupAssets(version)
}
