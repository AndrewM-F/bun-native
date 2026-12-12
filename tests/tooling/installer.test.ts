import { afterEach, expect, setDefaultTimeout, test } from 'bun:test'
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { copyFile, mkdir, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { dirname, join } from 'node:path'
import type { Readable } from 'node:stream'

// These cases spawn the installed launchers and write real integration files.
// Hosted Windows process startup put the slowest case at 5.43 s against
// bun:test's 5 s default (273 ms locally on macOS), which failed a correct run
// at the deadline (#714). The budget is file-scoped.
setDefaultTimeout(30_000)
import {
  dataDirectory,
  directorySource,
  install,
  integrationPaths,
  readState,
  recordIntegration,
  recover,
  rollback,
  uninstall,
  type UninstallPhase,
} from '../../scripts/native/installation.ts'
import { createBundle, integrate, launcherScript } from '../../scripts/native/installer.ts'
import {
  createUpdateManifest,
  signUpdate,
  verifyUpdate,
} from '../../scripts/native/update-manifest.ts'
import {
  cleanup,
  installed,
  keys,
  rejects,
  release,
  repository,
  requirements,
  signed,
  temporary,
} from './update-fixture.ts'

afterEach(cleanup)

const posix = process.platform !== 'win32'

async function waitForLeaseRemoval(root: string, name: string) {
  const directory = join(root, 'leases', name)
  const deadline = Date.now() + 8_000
  while ((await readdir(directory)).length && Date.now() < deadline) await Bun.sleep(20)
  expect(await readdir(directory)).toEqual([])
}

async function installTwo(root: string) {
  for (const [label, sequence] of [
    ['one', 1],
    ['two', 2],
  ] as const) {
    const update = await release(label, sequence)
    await install(
      root,
      verifyUpdate(update.bytes, update.signature, signed, requirements),
      directorySource(update.payload)
    )
  }
}

test('the current pointer follows install and rollback and is repaired by recovery', async () => {
  const root = join(await temporary(), 'install')
  await installTwo(root)
  const pointer = () => readFile(join(root, 'current'), 'utf8')
  const state = (await readState(root))!
  expect(await pointer()).toBe(`${state.current.directory}\n`)
  await rollback(root)
  expect(await pointer()).toBe(`${state.previous!.directory}\n`)
  // A crash between the state and pointer renames leaves the pointer on the retained release.
  await writeFile(join(root, 'current'), `${state.current.directory}\n`)
  await writeFile(join(root, 'current.abc.tmp'), 'partial')
  expect(await recover(root)).toEqual(['current.abc.tmp'])
  expect(await pointer()).toBe(`${state.previous!.directory}\n`)
})

test('recovery uses its owned-tree remover only for staging and unreferenced releases', async () => {
  const root = join(await temporary(), 'install')
  await mkdir(join(root, 'staging', 'partial'), { recursive: true })
  await mkdir(join(root, 'versions', 'orphan'), { recursive: true })
  await mkdir(join(root, 'data'), { recursive: true })
  await writeFile(join(root, 'data', 'keep'), 'data')
  const seen: string[] = []
  const removed = await recover(root, {
    removeTree: async (path, force) => {
      seen.push(path)
      await rm(path, { recursive: true, force })
    },
  })
  expect(removed).toEqual(['staging/partial', 'versions/orphan'])
  expect(seen.sort()).toEqual(
    [join(root, 'staging', 'partial'), join(root, 'versions', 'orphan')].sort()
  )
  expect(await readFile(join(root, 'data', 'keep'), 'utf8')).toBe('data')
})

test('a failed install removes its staging directory with the selected remover', async () => {
  const root = join(await temporary(), 'install')
  const update = await release('one', 1)
  const seen: Array<{ path: string; force: boolean }> = []
  await expect(
    install(
      root,
      verifyUpdate(update.bytes, update.signature, signed, requirements),
      directorySource(update.payload),
      {
        onPhase: (phase) => {
          if (phase === 'downloaded') throw new Error('injected failure')
        },
        removeTree: async (path, force) => {
          seen.push({ path, force })
          await rm(path, { recursive: true, force })
        },
      }
    )
  ).rejects.toThrow('injected failure')
  expect(seen).toHaveLength(1)
  expect(dirname(seen[0]!.path)).toBe(join(root, 'staging'))
  expect(seen[0]!.force).toBe(true)
  expect(await readdir(join(root, 'staging'))).toEqual([])
})

test.skipIf(!posix)(
  'the generated POSIX launcher runs the current release with the data directory',
  async () => {
    const root = join(await temporary(), 'install')
    const update = await release('one', 1, 'ed25519')
    // Replace the synthetic application with a script that reports its environment.
    const script = '#!/bin/sh\necho "$BUN_NATIVE_DATA_DIR|$1"\n'
    await writeFile(join(update.payload, 'application'), script)
    const manifestJson = JSON.parse(await readFile(join(update.payload, 'manifest.json'), 'utf8'))
    manifestJson.application.sha256 = new Bun.CryptoHasher('sha256').update(script).digest('hex')
    await writeFile(join(update.payload, 'manifest.json'), JSON.stringify(manifestJson))
    const manifest = await createUpdateManifest(update.payload, {
      product: 'dev.bun-native.example',
      version: '1.0.1',
      sequence: 1,
      trust: 'ed25519',
      protocol: requirements.protocol,
    })
    const bytes = Buffer.from(JSON.stringify(manifest))
    await install(
      root,
      verifyUpdate(bytes, Buffer.from(signUpdate(bytes, keys.privateKey)), signed, requirements),
      directorySource(update.payload)
    )
    const applications = join(await temporary(), 'applications')
    const [launcher, entry] = await integrate(root, {
      platform: process.platform as 'linux' | 'darwin',
      name: 'Example App',
      applications,
    })
    const run = Bun.spawnSync([launcher!, 'argument with space'], {
      stdout: 'pipe',
      stderr: 'pipe',
    })
    expect(run.exitCode).toBe(0)
    expect(run.stdout.toString()).toBe(`${dataDirectory(root)}|argument with space\n`)
    expect(await integrationPaths(root)).toEqual([entry!])
    // A tampered pointer that escapes versions/ is refused by the launcher.
    await writeFile(join(root, 'current'), '../../bin/sh\n')
    expect(Bun.spawnSync([launcher!], { stderr: 'pipe' }).exitCode).toBe(1)
  }
)

test('each launcher refuses a pointer that is not exactly versions/<name>', async () => {
  const root = join(await temporary(), 'install')
  await mkdir(join(root, 'bin'), { recursive: true })
  const launcher = join(root, 'bin', posix ? 'launch' : 'launch.cmd')
  await writeFile(launcher, launcherScript(posix ? 'linux' : 'win32', root), { mode: 0o755 })
  const run = async (pointer: string) => {
    await writeFile(join(root, 'current'), pointer)
    return Bun.spawnSync([launcher], { stdout: 'pipe', stderr: 'pipe' })
  }
  for (const pointer of [
    '',
    '../../bin/sh',
    '/versions/a',
    'versions',
    'versions/',
    'versions/.',
    'versions/..',
    'versions/...',
    'versions/../x',
    'versions/a/b',
    'versions/a b',
    'versions/a;b',
    'versions/a&b',
    'versions/a\\b',
    'versions/a\n../x',
  ])
    expect([pointer, (await run(pointer + '\n')).exitCode]).toEqual([pointer, 1])
  // A well-formed pointer passes validation and reaches the application.
  const release = join(root, 'versions', '1.0.0-dev.1')
  await mkdir(release, { recursive: true })
  if (posix)
    await writeFile(join(release, 'application'), '#!/bin/sh\necho reached\n', { mode: 0o755 })
  else await copyFile(process.execPath, join(release, 'application.exe'))
  await writeFile(join(root, 'current'), 'versions/1.0.0-dev.1\n')
  await writeFile(join(root, 'uninstalling'), '')
  expect(
    Bun.spawnSync([launcher, ...(posix ? [] : ['--version'])], { stdout: 'pipe', stderr: 'pipe' })
      .exitCode
  ).toBe(1)
  expect(await readdir(join(root, 'leases', '1.0.0-dev.1'))).toEqual([])
  await rm(join(root, 'uninstalling'))
  const reached = Bun.spawnSync([launcher, ...(posix ? [] : ['--version'])], {
    stdout: 'pipe',
    stderr: 'pipe',
  })
  expect(reached.exitCode).toBe(0)
  expect(reached.stdout.toString().trim()).not.toBe('')
})

test('platform integrations write a desktop entry, an app wrapper and a Start-menu command', async () => {
  for (const platform of ['linux', 'darwin', 'win32'] as const) {
    const root = join(await temporary(), 'install')
    await installTwo(root)
    const applications = join(await temporary(), 'menu')
    const [launcher, entry] = await integrate(root, { platform, name: 'Example App', applications })
    const product = 'dev.bun-native.example'
    if (platform === 'linux') {
      expect(entry).toBe(join(applications, `${product}.desktop`))
      const text = await readFile(entry!, 'utf8')
      expect(text).toContain(`Exec="${launcher}" %U`)
      expect(text).toContain('X-Bun-Native-Signing=unsigned-experimental')
    } else if (platform === 'darwin') {
      expect(entry).toBe(join(applications, 'Example App.app'))
      const plist = await readFile(join(entry!, 'Contents/Info.plist'), 'utf8')
      expect(plist).toContain('<string>dev.bun-native.example</string>')
      expect(plist).toContain('<string>1.0.2</string>')
      expect(await readFile(join(entry!, 'Contents/MacOS', product), 'utf8')).toBe(
        launcherScript('darwin', root)
      )
    } else {
      expect(launcher).toBe(join(root, 'bin', `${product}.cmd`))
      expect(await readFile(launcher!, 'utf8')).toContain('set "release=%release:/=\\%"')
      expect(await readFile(entry!, 'utf8')).toBe(`@echo off\r\ncall "${launcher}" %*\r\n`)
    }
  }
  const root = join(await temporary(), 'install')
  await rejects(integrate(root, { platform: 'linux', name: 'X', applications: root }), 'state')
  await installTwo(root)
  await rejects(integrate(root, { platform: 'linux', name: '../x', applications: root }), 'state')
  for (const unsafe of ['a"b', "a'b", 'a$b', 'a`b', 'a%b', 'a!b', 'a&b'])
    await rejects(
      integrate(root, { platform: 'win32', name: 'X', applications: join(root, unsafe) }),
      'state'
    )
  // Windows 8.3 short names, as in %TEMP% = C:\Users\RUNNER~1\AppData\Local\Temp, are valid.
  for (const platform of ['linux', 'darwin', 'win32'] as const) {
    const short = join(root, 'RUNNER~1', platform)
    const [, entry] = await integrate(root, { platform, name: 'X', applications: short })
    expect(entry!.startsWith(short)).toBe(true)
    expect(existsSync(entry!)).toBe(true)
  }
  await rejects(recordIntegration(join(await temporary(), 'none'), ['/x']), 'state')
})

test('uninstall removes releases and integrations but keeps user data unless purged', async () => {
  const root = join(await temporary(), 'install')
  await installTwo(root)
  const applications = join(await temporary(), 'menu')
  const [, entry] = await integrate(root, { platform: 'linux', name: 'Example App', applications })
  await writeFile(join(dataDirectory(root), 'settings.json'), '{"keep":true}\n')
  expect(await uninstall(root)).toEqual({ removed: [entry!], data: 'kept' })
  expect(existsSync(entry!)).toBe(false)
  expect((await readdir(root)).sort()).toEqual(['data'])
  expect(await readFile(join(dataDirectory(root), 'settings.json'), 'utf8')).toBe('{"keep":true}\n')
  // Reinstalling reuses the preserved data; a purge then removes the whole root.
  await installTwo(root)
  await installed(root, 'two')
  expect(await readFile(join(dataDirectory(root), 'settings.json'), 'utf8')).toBe('{"keep":true}\n')
  const calls: Array<{ path: string; force: boolean }> = []
  expect(
    await uninstall(root, {
      purgeData: true,
      removeTree: async (path, force) => {
        calls.push({ path, force })
        await rm(path, { recursive: true, force })
      },
    })
  ).toEqual({ removed: [], data: 'removed' })
  expect(calls).toContainEqual({ path: join(root, 'versions'), force: false })
  expect(calls).toContainEqual({ path: join(root, 'data'), force: true })
  expect(calls).toContainEqual({ path: root, force: true })
  expect(existsSync(root)).toBe(false)
  await rejects(uninstall(root), 'state')
  await installTwo(root)
  await writeFile(join(root, 'integration.json'), '{"paths":["relative"]}')
  await rejects(integrationPaths(root), 'state')
})

const crashScript = `
import { uninstall } from ${JSON.stringify(join(repository, 'scripts/native/installation.ts'))}
const [root, phase] = process.argv.slice(2)
await uninstall(root, { onPhase: (current) => { if (current === phase) process.kill(process.pid, 'SIGKILL') } })
`

test.skipIf(!posix)(
  'an uninstall killed at every phase completes on rerun or recovery and keeps data',
  async () => {
    const work = await temporary()
    const script = join(work, 'crash.ts')
    await writeFile(script, crashScript)
    for (const phase of ['locked', 'detached', 'committed'] as UninstallPhase[]) {
      const root = join(work, `install-${phase}`)
      await installTwo(root)
      const [, entry] = await integrate(root, {
        platform: 'linux',
        name: 'Example App',
        applications: join(work, `menu-${phase}`),
      })
      await writeFile(join(dataDirectory(root), 'notes.txt'), phase)
      const child = Bun.spawnSync([process.execPath, script, root, phase], {
        stdout: 'pipe',
        stderr: 'pipe',
        timeout: 30_000,
      })
      expect(child.signalCode).toBe('SIGKILL')
      if (phase === 'locked') {
        // Nothing was committed: the app is still installed and usable.
        await recover(root)
        await installed(root, 'two')
        expect(existsSync(entry!)).toBe(true)
      } else if (phase === 'committed') {
        // State is gone, so recovery alone removes the orphaned releases.
        await recover(root)
        expect(await readdir(join(root, 'versions'))).toEqual([])
        expect(existsSync(join(root, 'current'))).toBe(false)
      }
      expect(existsSync(entry!)).toBe(phase === 'locked')
      await uninstall(root)
      expect((await readdir(root)).sort()).toEqual(['data'])
      expect(existsSync(entry!)).toBe(false)
      expect(await readFile(join(dataDirectory(root), 'notes.txt'), 'utf8')).toBe(phase)
    }
  }
)

test('bundles carry the manifest, signature and verified payload, and reject mismatches', async () => {
  const outdir = await temporary()
  const update = await release('one', 1)
  const manifestPath = join(await temporary(), 'update.json')
  await writeFile(manifestPath, update.bytes)
  await writeFile(`${manifestPath}.sig`, update.signature!)
  const bundle = await createBundle(update.payload, manifestPath, outdir)
  expect(bundle.signed).toBe(true)
  expect(bundle.directory).toBe(
    join(outdir, `dev.bun-native.example-1.0.1-${process.platform}-${process.arch}`)
  )
  expect(await readFile(join(bundle.directory, 'update.json'))).toEqual(update.bytes)
  expect(await readFile(join(bundle.directory, 'README.txt'), 'utf8')).toContain(
    'OS code signature is NOT present'
  )
  // The bundle installs exactly like the original build directory.
  const root = join(await temporary(), 'install')
  await install(
    root,
    verifyUpdate(
      await readFile(join(bundle.directory, 'update.json')),
      await readFile(join(bundle.directory, 'update.json.sig')),
      signed,
      requirements
    ),
    directorySource(join(bundle.directory, 'payload'))
  )
  await installed(root, 'one')
  await expect(createBundle(update.payload, manifestPath, outdir)).rejects.toThrow()

  const unsigned = await release('two', 2, 'unsigned-experimental')
  const unsignedPath = join(await temporary(), 'update.json')
  await writeFile(unsignedPath, unsigned.bytes)
  const plain = await createBundle(unsigned.payload, unsignedPath, await temporary())
  expect(plain.signed).toBe(false)
  expect(await readFile(join(plain.directory, 'README.txt'), 'utf8')).toContain(
    'UNSIGNED EXPERIMENTAL'
  )
  await writeFile(`${unsignedPath}.sig`, update.signature!)
  await rejects(createBundle(unsigned.payload, unsignedPath, await temporary()), 'untrusted')
  await rm(`${unsignedPath}.sig`)
  await writeFile(join(unsigned.payload, 'manifest.json'), '{}')
  await rejects(createBundle(unsigned.payload, unsignedPath, await temporary()), 'integrity')
})

for (const signal of ['TERM', 'INT', 'HUP'] as const)
  test.skipIf(!posix)(
    `POSIX launcher forwards ${signal} and releases the live lease`,
    async () => {
      const root = join(await temporary(), 'install')
      const release = join(root, 'versions', 'signal-test')
      const launcher = join(root, 'bin', 'launch')
      const ready = join(root, 'ready')
      const stopped = join(root, 'stopped')
      const stop = join(root, 'stop')
      await mkdir(release, { recursive: true })
      await mkdir(join(root, 'bin'), { recursive: true })
      await writeFile(join(root, 'current'), 'versions/signal-test\n')
      await writeFile(launcher, launcherScript('linux', root), { mode: 0o755 })
      await writeFile(
        join(release, 'application'),
        `#!/bin/sh\ntrap 'printf stopped > "${stopped}"; exit 0' ${signal}\nprintf "%s" "$$" > "${ready}"\nwhile [ ! -e "${stop}" ]; do sleep 0.05; done\n`,
        { mode: 0o755 }
      )
      const child = Bun.spawn([launcher], { stdout: 'ignore', stderr: 'pipe' })
      try {
        const deadline = Date.now() + 10_000
        while (!existsSync(ready) && child.exitCode === null && Date.now() < deadline)
          await Bun.sleep(10)
        expect(existsSync(ready)).toBe(true)
        expect(Number((await readFile(ready, 'utf8')).trim())).toBe(child.pid)
        child.kill(`SIG${signal}`)
        const finished = await Promise.race([
          child.exited.then(() => true),
          Bun.sleep(10_000).then(() => false),
        ])
        expect(finished).toBe(true)
        expect(existsSync(stopped)).toBe(true)
        await waitForLeaseRemoval(root, 'signal-test')
      } finally {
        await writeFile(stop, '')
        if (child.exitCode === null) {
          child.kill('SIGKILL')
          await child.exited
        }
      }
    },
    30_000
  )

test.skipIf(!posix)(
  'POSIX launcher preserves a nonzero application exit and releases its lease',
  async () => {
    const root = join(await temporary(), 'install')
    const release = join(root, 'versions', 'exit-test')
    const launcher = join(root, 'bin', 'launch')
    await mkdir(release, { recursive: true })
    await mkdir(join(root, 'bin'), { recursive: true })
    await writeFile(join(root, 'current'), 'versions/exit-test\n')
    await writeFile(launcher, launcherScript('linux', root), { mode: 0o755 })
    await writeFile(join(release, 'application'), '#!/bin/sh\nexit 7\n', { mode: 0o755 })
    const child = Bun.spawnSync([launcher], { stdout: 'pipe', stderr: 'pipe' })
    expect(child.exitCode).toBe(7)
    await waitForLeaseRemoval(root, 'exit-test')
  }
)

test.skipIf(!posix)(
  'POSIX launcher delivers one group interrupt to the application',
  async () => {
    const root = join(await temporary(), 'install')
    const release = join(root, 'versions', 'group-test')
    const launcher = join(root, 'bin', 'launch')
    const ready = join(root, 'ready')
    const signals = join(root, 'signals')
    const stop = join(root, 'stop')
    await mkdir(release, { recursive: true })
    await mkdir(join(root, 'bin'), { recursive: true })
    await writeFile(join(root, 'current'), 'versions/group-test\n')
    await writeFile(launcher, launcherScript('linux', root), { mode: 0o755 })
    await writeFile(
      join(release, 'application'),
      `#!/bin/sh\ntrap 'echo int >> "${signals}"' INT\necho ready > "${ready}"\nwhile [ ! -e "${stop}" ]; do sleep 0.05; done\n`,
      { mode: 0o755 }
    )
    const child = Bun.spawn([launcher], { stdout: 'ignore', stderr: 'ignore', detached: true })
    try {
      const deadline = Date.now() + 10_000
      while (!existsSync(ready) && child.exitCode === null && Date.now() < deadline)
        await Bun.sleep(10)
      expect(existsSync(ready)).toBe(true)
      process.kill(-child.pid, 'SIGINT')
      await Bun.sleep(500)
      expect((await readFile(signals, 'utf8')).trim().split('\n')).toEqual(['int'])
    } finally {
      await writeFile(stop, '')
      const finished = await Promise.race([
        child.exited.then(() => true),
        Bun.sleep(5_000).then(() => false),
      ])
      if (!finished) {
        process.kill(-child.pid, 'SIGKILL')
        await child.exited
      }
    }
  },
  30_000
)

test.skipIf(!posix)(
  'POSIX lease watcher stops and retains the lease if process inspection fails',
  async () => {
    const root = join(await temporary(), 'install')
    const release = join(root, 'versions', 'watcher-test')
    const launcher = join(root, 'bin', 'launch')
    const tools = join(root, 'tools')
    const probe = join(root, 'probe')
    await mkdir(release, { recursive: true })
    await mkdir(join(root, 'bin'), { recursive: true })
    await mkdir(tools)
    await writeFile(join(root, 'current'), 'versions/watcher-test\n')
    await writeFile(launcher, launcherScript('linux', root), { mode: 0o755 })
    await writeFile(join(release, 'application'), '#!/bin/sh\nexit 0\n', { mode: 0o755 })
    await writeFile(
      join(tools, 'ps'),
      `#!/bin/sh\necho attempted >> "${probe}"\necho unavailable >&2\nexit 2\n`,
      { mode: 0o755 }
    )
    const app = Bun.spawnSync([launcher], {
      env: { ...process.env, PATH: `${tools}:${process.env.PATH}` },
      stdout: 'pipe',
      stderr: 'pipe',
    })
    expect(app.exitCode).toBe(0)
    const deadline = Date.now() + 8_000
    while (!existsSync(probe) && Date.now() < deadline) await Bun.sleep(20)
    expect(existsSync(probe)).toBe(true)
    await Bun.sleep(1_200)
    expect((await readFile(probe, 'utf8')).trim().split('\n')).toEqual(['attempted'])
    expect((await readdir(join(root, 'leases', 'watcher-test'))).length).toBe(1)
  },
  20_000
)

for (const mode of ['bash', 'no-bash', 'no-dev-fd'] as const)
  for (const descriptor of [10, 31])
    test.skipIf(!posix)(
      `POSIX watcher releases inherited descriptor ${descriptor} (${mode})`,
      async () => {
        const root = join(await temporary(), 'install')
        const release = join(root, 'versions', 'descriptor-test')
        const launcher = join(root, 'bin', 'launch')
        const ready = join(root, 'ready')
        await mkdir(release, { recursive: true })
        await mkdir(join(root, 'bin'), { recursive: true })
        await writeFile(join(root, 'current'), 'versions/descriptor-test\n')
        const script = launcherScript('linux', root)
        const selected =
          mode === 'no-bash'
            ? script.replaceAll('/bin/bash', '/missing-bun-native-bash')
            : mode === 'no-dev-fd'
              ? script.replaceAll('/dev/fd', '/missing-bun-native-fd')
              : script
        await writeFile(launcher, selected, { mode: 0o755 })
        await copyFile(process.execPath, join(release, 'application'))
        const stdio = Array.from({ length: descriptor + 1 }, (_, index) =>
          index === descriptor ? ('pipe' as const) : ('ignore' as const)
        )
        const app = `require('node:fs').closeSync(${descriptor}); require('node:fs').writeFileSync(${JSON.stringify(ready)}, 'ready'); setInterval(() => {}, 1000)`
        const child = spawn(launcher, ['-e', app], { stdio })
        const stream = child.stdio[descriptor] as Readable
        const eof = new Promise<void>((resolve, reject) => {
          stream.once('end', resolve)
          stream.once('error', reject)
          stream.resume()
        })
        try {
          const deadline = Date.now() + 10_000
          while (!existsSync(ready) && child.exitCode === null && Date.now() < deadline)
            await Bun.sleep(10)
          expect(existsSync(ready)).toBe(true)
          const closed = await Promise.race([
            eof.then(() => true),
            Bun.sleep(2_000).then(() => false),
          ])
          expect(closed).toBe(true)
          expect(child.exitCode).toBeNull()
        } finally {
          if (child.exitCode === null) child.kill('SIGTERM')
          await new Promise<void>((resolve) => {
            if (child.exitCode !== null || child.signalCode !== null) resolve()
            else child.once('exit', () => resolve())
          })
          stream.destroy()
        }
        if (mode === 'bash') await waitForLeaseRemoval(root, 'descriptor-test')
        else {
          await Bun.sleep(1_200)
          expect((await readdir(join(root, 'leases', 'descriptor-test'))).length).toBe(1)
        }
      },
      30_000
    )

test.skipIf(!posix)(
  'POSIX watcher without Bash cleans a lease when no high descriptors are inherited',
  async () => {
    const root = join(await temporary(), 'install')
    const release = join(root, 'versions', 'no-bash-test')
    const launcher = join(root, 'bin', 'launch')
    await mkdir(release, { recursive: true })
    await mkdir(join(root, 'bin'), { recursive: true })
    await writeFile(join(root, 'current'), 'versions/no-bash-test\n')
    await writeFile(
      launcher,
      launcherScript('linux', root).replaceAll('/bin/bash', '/missing-bun-native-bash'),
      { mode: 0o755 }
    )
    await writeFile(join(release, 'application'), '#!/bin/sh\nexit 0\n', { mode: 0o755 })
    const app = Bun.spawnSync([launcher], { stdout: 'pipe', stderr: 'pipe' })
    expect(app.exitCode).toBe(0)
    await waitForLeaseRemoval(root, 'no-bash-test')
  },
  20_000
)

for (const failingTool of ['mkfifo', 'rm'] as const)
  test.skipIf(!posix || !existsSync('/bin/bash'))(
    `POSIX watcher handles ${failingTool} failure conservatively`,
    async () => {
      const root = join(await temporary(), 'install')
      const release = join(root, 'versions', 'fifo-failure')
      const launcher = join(root, 'bin', 'launch')
      const tools = join(root, 'tools')
      const probe = join(root, 'probe')
      await mkdir(release, { recursive: true })
      await mkdir(join(root, 'bin'), { recursive: true })
      await mkdir(tools)
      await writeFile(join(root, 'current'), 'versions/fifo-failure\n')
      await writeFile(launcher, launcherScript('linux', root), { mode: 0o755 })
      await writeFile(join(release, 'application'), '#!/bin/sh\nexit 0\n', { mode: 0o755 })
      await writeFile(
        join(tools, failingTool),
        `#!/bin/sh\necho attempted > "${probe}"\nexit 2\n`,
        {
          mode: 0o755,
        }
      )
      const app = Bun.spawnSync([launcher], {
        env: { ...process.env, PATH: `${tools}:${process.env.PATH}` },
        stdout: 'pipe',
        stderr: 'pipe',
      })
      expect(app.exitCode).toBe(0)
      const deadline = Date.now() + 8_000
      while (!existsSync(probe) && Date.now() < deadline) await Bun.sleep(20)
      expect(existsSync(probe)).toBe(true)
      if (failingTool === 'mkfifo') {
        await waitForLeaseRemoval(root, 'fifo-failure')
      } else {
        await Bun.sleep(1_200)
        const leases = await readdir(join(root, 'leases', 'fifo-failure'))
        expect(leases).toHaveLength(1)
        expect(await readdir(join(root, 'leases', 'fifo-failure', leases[0]!))).toEqual(['wake'])
      }
    },
    20_000
  )
