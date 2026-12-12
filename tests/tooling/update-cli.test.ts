import { afterEach, expect, test } from 'bun:test'
import { existsSync } from 'node:fs'
import { copyFile, mkdir, readFile, readdir, realpath, rm, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import toolchain from '../../toolchain.json'
import { fileDigest } from '../../scripts/native/artifact.ts'
import { compileApplication } from '../../scripts/native/compile.ts'
import { inspectBunExecutable } from '../../scripts/native/inspect.ts'
import { inspectBunRuntime } from '../../scripts/native/inspect-runtime.ts'
import { cleanup, repository, temporary } from './update-fixture.ts'

afterEach(cleanup)

const windows = process.platform === 'win32'
const suffix = windows ? '.exe' : ''
const testCleanupAssets = async () => ({
  helper: Buffer.from('fixture helper'),
  bootstrap: Buffer.from('fixture bootstrap'),
})

function cli(...args: string[]) {
  const result = Bun.spawnSync(
    [process.execPath, join(repository, 'scripts/release-update.ts'), ...args],
    { stdout: 'pipe', stderr: 'pipe', timeout: 60_000 }
  )
  return { code: result.exitCode, out: result.stdout.toString(), err: result.stderr.toString() }
}

function ok(...args: string[]) {
  const result = cli(...args)
  expect({ args, ...result }).toMatchObject({ code: 0, err: '' })
  return result.out
}

/**
 * A build output whose application is a real executable: a copy of the running Bun, so
 * the same test runs on every platform. `label.txt` tells releases apart.
 */
async function executableBuild(
  label: string,
  resource = false,
  source = process.execPath
): Promise<string> {
  const directory = await temporary()
  const application = join(directory, `application${suffix}`)
  await copyFile(source, application)
  await writeFile(join(directory, `bun-native-host${suffix}`), `host ${label}\n`)
  await writeFile(join(directory, 'label.txt'), label)
  if (resource) await writeFile(join(directory, '000-resource.txt'), 'live resource')
  const manifest = {
    schemaVersion: 1,
    target: { os: process.platform, architecture: process.arch },
    toolchain: { bun: { revision: toolchain.bun.revision } },
    application: { file: `application${suffix}`, ...(await fileDigest(application)) },
    host: {
      file: `bun-native-host${suffix}`,
      ...(await fileDigest(join(directory, `bun-native-host${suffix}`))),
    },
  }
  await writeFile(join(directory, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n')
  return directory
}

// The application prints what the launcher gave it and exits with the requested code.
const report = [
  '-e',
  `const { dirname, join } = require('node:path');
   console.log(JSON.stringify({
     label: require('node:fs').readFileSync(join(dirname(process.execPath), 'label.txt'), 'utf8'),
     data: process.env.BUN_NATIVE_DATA_DIR,
     root: process.env.BUN_NATIVE_INSTALL_ROOT,
     release: process.env.BUN_NATIVE_RELEASE,
     argument: process.argv.at(-1),
   }));
   process.exitCode = Number(process.argv.at(-1)) || 0`,
]

// The application reports a passed health check through @bun-native/core.
const reportHealth = [
  '-e',
  `const core = require(${JSON.stringify(join(repository, 'packages/runtime/src/installation.ts'))});
   const pending = core.installedRelease().healthPending;
   core.reportHealthy().then((reported) => console.log(JSON.stringify({ pending, reported })))`,
]

test('keyed signing, rotation, health-checked install and verified launch through the CLI', async () => {
  const work = await temporary()
  const root = join(work, 'install')
  const key = (name: string) => [join(work, `${name}.pem`), join(work, `${name}.pub.pem`)] as const
  const [firstPrivate, firstPublic] = key('first')
  const [secondPrivate, secondPublic] = key('second')
  const first = JSON.parse(
    ok('keygen', '--private-key', firstPrivate, '--public-key', firstPublic)
  ) as { key: string }
  ok('keygen', '--private-key', secondPrivate, '--public-key', secondPublic)
  if (!windows) expect((await Bun.file(firstPrivate).stat()).mode & 0o777).toBe(0o600)
  expect(
    cli('keygen', '--private-key', firstPrivate, '--public-key', join(work, 'x.pem')).err
  ).toContain('already exists')
  expect(existsSync(join(work, 'x.pem'))).toBe(false)

  const keysV1 = join(work, 'keys-1.json')
  expect(
    cli('key-set', '--product', 'dev.bun-native.cli', '--version', '1', '--public-key', firstPublic)
      .code
  ).toBe(1)
  ok(
    'key-set',
    '--product',
    'dev.bun-native.cli',
    '--version',
    '1',
    '--minimum-sequence',
    '1',
    '--public-key',
    firstPublic,
    '--out',
    keysV1
  )
  // Version 2 adds the second key; a key the current set trusts signs it.
  const keysV2 = join(work, 'keys-2.json')
  ok(
    'key-set',
    '--product',
    'dev.bun-native.cli',
    '--version',
    '2',
    '--minimum-sequence',
    '1',
    '--public-key',
    firstPublic,
    '--public-key',
    secondPublic,
    '--out',
    keysV2
  )
  ok('sign', keysV2, '--private-key', firstPrivate, '--keyed')
  expect((await readFile(`${keysV2}.sig`, 'utf8')).startsWith(`${first.key} `)).toBe(true)

  const publish = async (label: string, sequence: number, signer: string) => {
    const payload = await executableBuild(label)
    const manifest = join(work, `${label}.json`)
    ok(
      'manifest',
      payload,
      '--product',
      'dev.bun-native.cli',
      '--version',
      `3.0.${sequence}`,
      '--sequence',
      String(sequence),
      '--signed',
      '--out',
      manifest
    )
    ok('sign', manifest, '--private-key', signer, '--keyed')
    return { payload, manifest }
  }
  const one = await publish('one', 1, firstPrivate)
  ok('install', one.manifest, '--root', root, '--payload', one.payload, '--key-set', keysV1)
  // A manifest signed by the second key is refused until the rotation is shipped with it.
  const two = await publish('two', 2, secondPrivate)
  const install = ['install', two.manifest, '--root', root, '--payload', two.payload]
  expect(cli(...install, '--key-set', keysV1).err).toContain('is not a trusted key')
  const installed = JSON.parse(
    ok(...install, '--key-set', keysV1, '--rotation', keysV2, '--health-limit', '1')
  ) as { health: unknown }
  expect(installed.health).toEqual({ status: 'pending', attempts: 0, limit: 1 })
  expect(JSON.parse(await readFile(join(root, 'keys.json'), 'utf8')).version).toBe(2)

  // The CLI launch verifies, counts the start attempt and passes the environment through.
  const status = JSON.parse(ok('status', '--root', root)) as { release: string; version: string }
  expect(status.version).toBe('3.0.2')
  const launched = cli('launch', '--root', root, '--key-set', keysV1, '--', ...report, '7')
  expect(launched.code).toBe(7)
  expect(JSON.parse(launched.out)).toEqual({
    label: 'two',
    data: join(root, 'data'),
    root,
    release: status.release,
    argument: '7',
  })
  // The only allowed start went unconfirmed, so the next launch rolls back to release one.
  const fallback = cli('launch', '--root', root, '--', ...report, '0')
  expect(fallback.code).toBe(0)
  expect(fallback.err).toContain('Rolled back release 3.0.2 (unconfirmed)')
  expect(JSON.parse(fallback.out).label).toBe('one')
  // Version 3 revokes the first key, which signed release one: starting it is now refused.
  const keysV3 = join(work, 'keys-3.json')
  ok(
    'key-set',
    '--product',
    'dev.bun-native.cli',
    '--version',
    '3',
    '--minimum-sequence',
    '1',
    '--public-key',
    secondPublic,
    '--revoke',
    first.key,
    '--out',
    keysV3
  )
  ok('sign', keysV3, '--private-key', secondPrivate, '--keyed')
  ok('rotate', keysV3, '--root', root, '--key-set', keysV1)
  const revoked = cli('launch', '--root', root, '--', ...report)
  expect(revoked).toMatchObject({ code: 1, out: '' })
  expect(revoked.err).toContain(`signed by revoked key ${first.key}`)
  // The failed sequence cannot be installed again.
  expect(cli(...install, '--key-set', keysV3).err).toContain('does not advance failed release 2')

  const three = await publish('three', 3, secondPrivate)
  ok(
    'install',
    three.manifest,
    '--root',
    root,
    '--payload',
    three.payload,
    '--key-set',
    keysV3,
    '--health-limit',
    '2'
  )
  const current = JSON.parse(ok('status', '--root', root)) as { release: string }
  expect(cli('confirm', '--root', root, '--release', 'f'.repeat(64)).err).toContain(
    'is not the current release'
  )
  // The application reports its own health; the launcher confirms the pending release.
  const healthy = cli('launch', '--root', root, '--', ...reportHealth)
  expect(healthy).toMatchObject({ code: 0, err: '' })
  expect(JSON.parse(healthy.out)).toEqual({ pending: true, reported: true })
  expect(await readdir(join(root, 'health'))).toEqual([])
  const again = cli('launch', '--root', root, '--', ...reportHealth)
  expect(JSON.parse(again.out)).toEqual({ pending: false, reported: false })
  ok('confirm', '--root', root, '--release', current.release)
  expect(
    cli('report-unhealthy', '--root', root, '--release', current.release, '--key-set', keysV3).err
  ).toContain('already confirmed healthy')
  expect(cli('status', '--root', root, '--', 'x')).toMatchObject({ code: 1 })
}, 120_000)

test('the compiled verifying launcher starts the current release and refuses a modified one', async () => {
  const work = await temporary()
  const root = join(work, 'install')
  const launcher = join(work, `launcher${suffix}`)
  if (windows) {
    const { main } = await import('../../scripts/release-update.ts')
    await main(['launcher', '--out', launcher], testCleanupAssets)
  } else ok('launcher', '--out', launcher)
  expect(cli('launcher', '--out', launcher).err).toContain('already exists')
  const payload = await executableBuild('one')
  const manifest = join(work, 'one.json')
  ok(
    'manifest',
    payload,
    '--product',
    'dev.bun-native.cli',
    '--version',
    '1.0.0',
    '--sequence',
    '1',
    '--unsigned-experimental',
    '--out',
    manifest
  )
  ok('install', manifest, '--root', root, '--payload', payload, '--unsigned-experimental')
  const menu = join(work, 'menu')
  const created = JSON.parse(
    ok(
      'integrate',
      '--root',
      root,
      '--name',
      'CLI App',
      '--applications',
      menu,
      '--verified-launcher',
      launcher
    )
  ) as { created: string[] }
  const installedLauncher = created.created[0]!
  expect(installedLauncher).toBe(join(root, 'bin', `dev.bun-native.cli${suffix}`))
  const run = () =>
    Bun.spawnSync([installedLauncher, ...report, '5'], { stdout: 'pipe', stderr: 'pipe' })
  const started = run()
  expect(started.exitCode).toBe(5)
  // The launcher finds the root from its resolved executable path (/private/var on macOS).
  const resolvedRoot = await realpath(root)
  expect(JSON.parse(started.stdout.toString())).toMatchObject({
    label: 'one',
    data: join(resolvedRoot, 'data'),
    root: resolvedRoot,
  })
  if (process.platform === 'darwin') {
    const wrapper = join(menu, 'CLI App.app', 'Contents', 'MacOS', 'dev.bun-native.cli')
    expect(await readFile(wrapper, 'utf8')).toContain(installedLauncher)
  }
  // Unlike the pointer script, the verified launcher re-hashes the release on every start.
  const [release] = await readdir(join(root, 'versions'))
  await writeFile(join(root, 'versions', release!, 'label.txt'), 'tampered')
  const refused = run()
  expect(refused.exitCode).toBe(1)
  expect(refused.stderr.toString()).toContain('label.txt')
}, 120_000)

test.skipIf(windows)(
  'the AOT verifying launcher forwards TERM and HUP and releases its lease',
  async () => {
    const work = await temporary()
    const root = join(work, 'install')
    const launcher = join(work, 'launcher')
    const payload = await executableBuild('signals')
    const manifest = join(work, 'signals.json')
    ok('launcher', '--out', launcher)
    ok(
      'manifest',
      payload,
      '--product',
      'dev.bun-native.signals',
      '--version',
      '1.0.0',
      '--sequence',
      '1',
      '--unsigned-experimental',
      '--out',
      manifest
    )
    ok('install', manifest, '--root', root, '--payload', payload, '--unsigned-experimental')
    const installed = JSON.parse(
      ok(
        'integrate',
        '--root',
        root,
        '--name',
        'Signal App',
        '--applications',
        join(work, 'menu'),
        '--verified-launcher',
        launcher
      )
    ) as { created: string[] }
    for (const signal of ['SIGTERM', 'SIGHUP'] as const) {
      const ready = join(work, `${signal}.ready`)
      const received = join(work, `${signal}.received`)
      const script = join(work, `${signal}.js`)
      await writeFile(
        script,
        `const fs = require('node:fs');
      const [signal, ready, received] = process.argv.slice(2);
      process.on(signal, () => { fs.writeFileSync(received, 'received'); process.exit(0) });
      fs.writeFileSync(ready, 'ready'); setInterval(() => {}, 1000)`
      )
      const child = Bun.spawn([installed.created[0]!, script, signal, ready, received], {
        stdout: 'ignore',
        stderr: 'pipe',
      })
      try {
        const deadline = Date.now() + 30_000
        while (!existsSync(ready) && child.exitCode === null && Date.now() < deadline)
          await Bun.sleep(10)
        expect(existsSync(ready)).toBe(true)
        child.kill(signal)
        expect(await Promise.race([child.exited, Bun.sleep(10_000).then(() => 'timeout')])).toBe(0)
        expect(await readFile(received, 'utf8')).toBe('received')
        const groups = await readdir(join(root, 'leases'))
        for (const group of groups) expect(await readdir(join(root, 'leases', group))).toEqual([])
      } finally {
        if (child.exitCode === null) {
          child.kill('SIGKILL')
          await child.exited
        }
      }
    }
  },
  120_000
)

test('a self-contained bundle installs, integrates and starts without Bun or the repository', async () => {
  const work = await temporary()
  const [privateKey, publicKey] = [join(work, 'key.pem'), join(work, 'key.pub.pem')]
  ok('keygen', '--private-key', privateKey, '--public-key', publicKey)
  const keySet = join(work, 'keys.json')
  ok(
    'key-set',
    '--product',
    'dev.bun-native.cli',
    '--version',
    '1',
    '--public-key',
    publicKey,
    '--out',
    keySet
  )
  const payload = await executableBuild('bundled')
  const manifest = join(work, 'update.json')
  ok(
    'manifest',
    payload,
    '--product',
    'dev.bun-native.cli',
    '--version',
    '1.0.0',
    '--sequence',
    '1',
    '--signed',
    '--out',
    manifest
  )
  ok('sign', manifest, '--private-key', privateKey, '--keyed')
  const bundles = join(work, 'bundles')
  await mkdir(bundles)
  expect(
    cli('bundle', manifest, '--payload', payload, '--out', bundles, '--key-set', keySet).err
  ).toContain('--self-contained')
  const bundleArgs = [
    'bundle',
    manifest,
    '--payload',
    payload,
    '--out',
    bundles,
    '--self-contained',
    '--key-set',
    keySet,
  ]
  if (windows) {
    const { main } = await import('../../scripts/release-update.ts')
    await expect(
      main(bundleArgs, async () => {
        throw new Error('asset download failed')
      })
    ).rejects.toThrow('asset download failed')
    expect(await readdir(bundles)).toEqual([])
    await main(bundleArgs, testCleanupAssets)
  } else ok(...bundleArgs)
  const [name] = await readdir(bundles)
  const bundle = join(bundles, name!)
  expect((await readdir(bundle)).sort()).toEqual(
    [
      'README.txt',
      `bun-native-update${suffix}`,
      'keys.json',
      `launcher${suffix}`,
      'payload',
      'update.json',
      'update.json.sig',
    ].sort()
  )
  expect(await readFile(join(bundle, 'README.txt'), 'utf8')).toContain('--key-set keys.json')
  for (const executable of [`bun-native-update${suffix}`, `launcher${suffix}`]) {
    const bytes = await readFile(join(bundle, executable))
    expect(inspectBunExecutable(bytes).hasCompiledProgram).toBe(true)
    expect(inspectBunRuntime(bytes)).toMatchObject({ jit: 'unused', interpreter: 'unused' })
  }

  // Run from inside the bundle with no Bun on PATH, as on a clean machine.
  const root = join(work, 'install')
  const tool = join(bundle, `bun-native-update${suffix}`)
  const env = windows
    ? { SystemRoot: process.env['SystemRoot'] ?? 'C:\\Windows' }
    : { PATH: '/usr/bin:/bin' }
  const run = (...args: string[]) => {
    const result = Bun.spawnSync([tool, ...args], {
      cwd: bundle,
      env,
      stdout: 'pipe',
      stderr: 'pipe',
    })
    expect({ args, code: result.exitCode, err: result.stderr.toString() }).toMatchObject({
      code: 0,
      err: '',
    })
    return result.stdout.toString()
  }
  run('install', 'update.json', '--payload', 'payload', '--root', root, '--key-set', 'keys.json')
  const menu = join(work, 'menu')
  const created = JSON.parse(
    run(
      'integrate',
      '--root',
      root,
      '--name',
      'Bundled App',
      '--applications',
      menu,
      '--verified-launcher',
      `launcher${suffix}`
    )
  ) as { created: string[] }
  const started = Bun.spawnSync([created.created[0]!, ...report, '3'], {
    env,
    stdout: 'pipe',
    stderr: 'pipe',
  })
  expect(started.exitCode).toBe(3)
  expect(JSON.parse(started.stdout.toString()).label).toBe('bundled')
  const compiled = Bun.spawnSync([tool, 'launcher', '--out', join(work, 'refused')], {
    env,
    stderr: 'pipe',
  })
  expect(compiled.exitCode).toBe(1)
  expect(compiled.stderr.toString()).toContain('needs the Bun Native repository')
}, 180_000)

/** Release 1.0.1 confirmed, then 1.0.2 installed awaiting its health check. */
async function installPending(work: string): Promise<string> {
  const root = join(work, 'install')
  for (const [label, sequence, health] of [
    ['first', '1', []],
    ['second', '2', ['--health-limit', '3']],
  ] as const) {
    const payload = await executableBuild(label)
    const manifest = join(work, `${label}.json`)
    ok(
      'manifest',
      payload,
      '--product',
      'dev.bun-native.cli',
      '--version',
      `1.0.${sequence}`,
      '--sequence',
      sequence,
      '--unsigned-experimental',
      '--out',
      manifest
    )
    ok(
      'install',
      manifest,
      '--root',
      root,
      '--payload',
      payload,
      '--unsigned-experimental',
      ...health
    )
  }
  return root
}

test('a concurrent start of the same pending release cannot erase another launch report', async () => {
  const work = await temporary()
  const root = await installPending(work)
  // Launch A reports health at once, then keeps running until the test lets it exit.
  const go = join(work, 'go')
  const reportThenWait = [
    '-e',
    `const core = require(${JSON.stringify(join(repository, 'packages/runtime/src/installation.ts'))});
     const { existsSync } = require('node:fs');
     core.reportHealthy().then(() => {
       const wait = setInterval(() => { if (existsSync(${JSON.stringify(go)})) clearInterval(wait) }, 20);
     })`,
  ]
  const first = Bun.spawn(
    [
      process.execPath,
      join(repository, 'scripts/release-update.ts'),
      'launch',
      '--root',
      root,
      '--',
      ...reportThenWait,
    ],
    { stdout: 'pipe', stderr: 'pipe' }
  )
  const mailbox = join(root, 'health')
  const reported = async () => {
    for (const name of existsSync(mailbox) ? await readdir(mailbox) : [])
      if ((await readFile(join(mailbox, name), 'utf8')).length) return name
    return undefined
  }
  const deadline = Date.now() + 30_000
  while (!(await reported()) && first.exitCode === null && Date.now() < deadline) await Bun.sleep(5)
  // Launch B of the same pending release starts and exits without reporting.
  const second = cli('launch', '--root', root, '--', ...report, '0')
  expect(second).toMatchObject({ code: 0, err: '' })
  expect(JSON.parse(second.out).label).toBe('second')
  await writeFile(go, '')
  expect(await first.exited).toBe(0)
  expect(await new Response(first.stderr).text()).toBe('')
  // A's report confirmed the release, and no launch left a mailbox behind.
  const after = cli('launch', '--root', root, '--', ...reportHealth)
  expect(JSON.parse(after.out)).toEqual({ pending: false, reported: false })
  expect(await readdir(mailbox)).toEqual([])
}, 120_000)

test('a report survives a busy installation lock while running and after exit', async () => {
  const runtime = JSON.stringify(join(repository, 'packages/runtime/src/installation.ts'))
  const launchWith = (root: string, script: string) =>
    Bun.spawn(
      [
        process.execPath,
        join(repository, 'scripts/release-update.ts'),
        'launch',
        '--root',
        root,
        '--',
        '-e',
        script,
      ],
      { stdout: 'pipe', stderr: 'pipe' }
    )
  const pending = async (root: string) =>
    JSON.parse(cli('launch', '--root', root, '--', ...reportHealth).out) as {
      pending: boolean
      reported: boolean
    }

  // While running: the app holds the lock as a live process across several polls, then frees it.
  const running = await installPending(await temporary())
  const lock = JSON.stringify(join(running, 'lock'))
  const whileRunning = launchWith(
    running,
    `const { writeFileSync, rmSync } = require('node:fs');
     writeFileSync(${lock}, process.pid + '\\n');
     require(${runtime}).reportHealthy().then(async () => {
       await Bun.sleep(700);
       rmSync(${lock});
       await Bun.sleep(700);
     })`
  )
  expect(await whileRunning.exited).toBe(0)
  expect(await new Response(whileRunning.stderr).text()).toBe('')
  expect(await pending(running)).toEqual({ pending: false, reported: false })

  // After exit: a live process (this test) holds the lock when the app has already exited.
  const exited = await installPending(await temporary())
  const exitedLock = join(exited, 'lock')
  const afterExit = launchWith(
    exited,
    `const { writeFileSync } = require('node:fs');
     writeFileSync(${JSON.stringify(exitedLock)}, ${process.pid} + '\\n');
     require(${runtime}).reportHealthy()`
  )
  const deadline = Date.now() + 30_000
  const lockOwner = () => readFile(exitedLock, 'utf8').catch(() => '')
  // The launcher itself briefly locks during startup. Wait for the child to
  // write the test process's PID, not just for any lock file to appear.
  while ((await lockOwner()).trim() !== String(process.pid) && Date.now() < deadline)
    await Bun.sleep(5)
  expect((await lockOwner()).trim()).toBe(String(process.pid))
  await Bun.sleep(700)
  expect(afterExit.exitCode).toBeNull()
  await rm(exitedLock)
  expect(await afterExit.exited).toBe(0)
  expect(await new Response(afterExit.stderr).text()).toBe('')
  expect(await pending(exited)).toEqual({ pending: false, reported: false })
}, 120_000)

test.each(['verified', 'script', 'aot'] as const)(
  'updates remain usable while an older release executable is running (%s)',
  async (mode) => {
    const work = await temporary()
    const root = join(work, 'install')
    const ready = join(work, 'running')
    const stop = join(work, 'stop')
    const waitScript = join(work, 'wait.js')
    await writeFile(
      waitScript,
      `require('node:fs').writeFileSync(${JSON.stringify(ready)}, 'ready');
      const timer = setInterval(() => { if (require('node:fs').existsSync(${JSON.stringify(stop)})) clearInterval(timer) }, 20)`
    )
    const compiled = join(work, `compiled${suffix}`)
    if (mode === 'aot') compileApplication(waitScript, compiled, repository)
    const installVersion = async (sequence: number) => {
      const payload = await executableBuild(
        `live-${sequence}`,
        sequence === 1,
        mode === 'aot' && sequence === 1 ? compiled : process.execPath
      )
      const manifest = join(work, `live-${sequence}.json`)
      ok(
        'manifest',
        payload,
        '--product',
        'dev.bun-native.live',
        '--version',
        `1.0.${sequence}`,
        '--sequence',
        String(sequence),
        '--unsigned-experimental',
        '--out',
        manifest
      )
      return cli(
        'install',
        manifest,
        '--root',
        root,
        '--payload',
        payload,
        '--unsigned-experimental'
      )
    }
    expect(await installVersion(1)).toMatchObject({ code: 0, err: '' })
    const prefix =
      mode !== 'script'
        ? [
            process.execPath,
            join(repository, 'scripts/release-update.ts'),
            'launch',
            '--root',
            root,
            '--',
          ]
        : [
            JSON.parse(
              ok(
                'integrate',
                '--root',
                root,
                '--name',
                'Live App',
                '--applications',
                join(work, 'menu')
              )
            ).created[0] as string,
          ]
    const child = Bun.spawn([...prefix, waitScript], { stdout: 'pipe', stderr: 'pipe' })
    try {
      const deadline = Date.now() + 30_000
      while (!existsSync(ready) && child.exitCode === null && Date.now() < deadline)
        await Bun.sleep(10)
      if (!existsSync(ready)) {
        if (child.exitCode === null) child.kill()
        await child.exited
        throw new Error(
          `Launcher exited ${child.exitCode}: ${await new Response(child.stderr).text()}`
        )
      }
      expect(await installVersion(2)).toMatchObject({ code: 0, err: '' })
      const firstDirectory = (await readdir(join(root, 'versions'))).find((name) =>
        name.startsWith('1.0.1-')
      )!
      const beforeFiles = (await readdir(join(root, 'versions', firstDirectory))).sort()
      const third = await installVersion(3)
      const afterFiles = existsSync(join(root, 'versions', firstDirectory))
        ? (await readdir(join(root, 'versions', firstDirectory))).sort()
        : []
      const observed = JSON.parse(await readFile(join(root, 'state.json'), 'utf8')) as {
        current: { version: string }
        previous: { version: string }
      }
      const versions = await readdir(join(root, 'versions'))
      const launchAfterUpdate = cli('launch', '--root', root, '--', ...report, '0')
      expect(third).toMatchObject({ code: 0, err: '' })
      expect(afterFiles).toEqual(beforeFiles)
      expect(observed.current.version).toBe('1.0.3')
      expect(observed.previous.version).toBe('1.0.2')
      expect(versions).toContain(firstDirectory)
      expect(cli('uninstall', '--root', root).err).toContain(
        'running or has an unresolved launch lease'
      )
      expect(launchAfterUpdate).toMatchObject({ code: 0, err: '' })
      expect(JSON.parse(launchAfterUpdate.out).label).toBe('live-3')
      expect(child.exitCode).toBeNull()
    } finally {
      await writeFile(stop, '')
      const ended = await Promise.race([
        child.exited.then(() => true),
        Bun.sleep(5_000).then(() => false),
      ])
      if (!ended) {
        child.kill()
        await child.exited
      }
    }
    if (mode === 'script' && !windows) {
      const groups = await readdir(join(root, 'leases'))
      const deadline = Date.now() + 8_000
      while (Date.now() < deadline) {
        const active = await Promise.all(groups.map((name) => readdir(join(root, 'leases', name))))
        if (active.every((entries) => entries.length === 0)) break
        await Bun.sleep(20)
      }
    }
    const recovered = JSON.parse(ok('recover', '--root', root)) as { removed: string[] }
    expect(recovered.removed.some((path) => path.startsWith('versions/1.0.1-'))).toBe(true)
  },
  120_000
)

test('a killed launcher leaves its lease and blocks uninstall', async () => {
  const work = await temporary()
  const root = join(work, 'install')
  const ready = join(work, 'ready')
  const stop = join(work, 'stop')
  const script = join(work, 'wait.js')
  const payload = await executableBuild('lease')
  const manifest = join(work, 'lease.json')
  ok(
    'manifest',
    payload,
    '--product',
    'dev.bun-native.lease',
    '--version',
    '1.0.0',
    '--sequence',
    '1',
    '--unsigned-experimental',
    '--out',
    manifest
  )
  ok('install', manifest, '--root', root, '--payload', payload, '--unsigned-experimental')
  await writeFile(
    script,
    `require('node:fs').writeFileSync(${JSON.stringify(ready)}, 'ready');
    const timer = setInterval(() => { if (require('node:fs').existsSync(${JSON.stringify(stop)})) clearInterval(timer) }, 20)`
  )
  const launcher = Bun.spawn(
    [
      process.execPath,
      join(repository, 'scripts/release-update.ts'),
      'launch',
      '--root',
      root,
      '--',
      script,
    ],
    { stdout: 'ignore', stderr: 'ignore' }
  )
  try {
    const deadline = Date.now() + 30_000
    while (!existsSync(ready) && launcher.exitCode === null && Date.now() < deadline)
      await Bun.sleep(10)
    expect(existsSync(ready)).toBe(true)
    launcher.kill('SIGKILL')
    await launcher.exited
    const groups = await readdir(join(root, 'leases'))
    expect(groups.length).toBe(1)
    expect((await readdir(join(root, 'leases', groups[0]!))).length).toBe(1)
    expect(cli('uninstall', '--root', root).err).toContain('unresolved launch lease')
    expect(existsSync(join(root, 'state.json'))).toBe(true)
  } finally {
    await writeFile(stop, '')
    if (launcher.exitCode === null) {
      launcher.kill('SIGKILL')
      await launcher.exited
    }
  }
}, 120_000)
