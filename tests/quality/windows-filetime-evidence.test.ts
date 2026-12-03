import { expect, test } from 'bun:test'
import {
  parseFiletimeEvidence,
  runFiletimeEvidence,
  setWindowsFiletime,
  windowsFiletimeEvidence,
} from '../native/windows-filetime.ts'

test('bounded evidence runner returns raw subprocess success and failure', () => {
  const success = runFiletimeEvidence(
    [process.execPath, '-e', "process.stdout.write('123'); process.stderr.write('marker')"],
    process.env
  )
  expect(success.success).toBe(true)
  expect(Buffer.from(success.stdout).toString()).toBe('123')
  expect(Buffer.from(success.stderr).toString()).toBe('marker')
  const failure = runFiletimeEvidence([process.execPath, '-e', 'process.exit(7)'], process.env)
  expect(failure.success).toBe(false)
  expect(failure.exitCode).toBe(7)
})

test('Windows FILETIME evidence accepts only bounded unsigned decimal ticks', () => {
  expect(parseFiletimeEvidence(' 116444736000000000\n')).toBe('116444736000000000')
  expect(parseFiletimeEvidence('18446744073709551615')).toBe('18446744073709551615')
  for (const invalid of ['', '-1', '01', '1.0', '18446744073709551616', '1\n2'])
    expect(parseFiletimeEvidence(invalid)).toBeNull()
  if (process.platform !== 'win32') expect(windowsFiletimeEvidence('ignored')).toBeNull()
})

test('failure evidence passes the path as data and never masks the original failure', () => {
  const path = 'C:\\fixture with spaces\\test.txt'
  const ok = windowsFiletimeEvidence(path, 'win32', (command, env) => {
    expect(command.slice(1, 4)).toEqual(['-NoProfile', '-NonInteractive', '-EncodedCommand'])
    expect(command.join(' ')).not.toContain(path)
    expect(env['BUN_NATIVE_MTIME_EVIDENCE_PATH']).toBe(path)
    return { success: true, stdout: Buffer.from('116444736000000000') }
  })
  expect(ok).toBe('116444736000000000')
  expect(
    windowsFiletimeEvidence(path, 'linux', () => {
      throw new Error('must not run')
    })
  ).toBeNull()
  expect(
    windowsFiletimeEvidence(path, 'win32', () => {
      throw new Error('failed')
    })
  ).toBeNull()
  expect(
    windowsFiletimeEvidence(path, 'win32', () => ({ success: false, stdout: Buffer.from('1') }))
  ).toBeNull()
  expect(
    windowsFiletimeEvidence(path, 'win32', () => ({ success: true, stdout: Buffer.alloc(65) }))
  ).toBeNull()
  expect(
    windowsFiletimeEvidence(path, 'win32', () => ({
      success: true,
      stdout: Buffer.from('not ticks'),
    }))
  ).toBeNull()
})

test('boundary timestamp setting passes file and ticks as data and rejects invalid inputs', () => {
  const path = 'C:\\private directory\\fixture.txt'
  const ticks = '133444736000009999'
  expect(
    setWindowsFiletime(path, ticks, 'win32', (command, env) => {
      expect(command.join(' ')).not.toContain(path)
      expect(env['BUN_NATIVE_MTIME_EVIDENCE_PATH']).toBe(path)
      expect(env['BUN_NATIVE_MTIME_TICKS']).toBe(ticks)
      return { success: true, stdout: new Uint8Array() }
    })
  ).toBe(true)
  for (const invalid of ['', '-1', '01', '2650467744000000000'])
    expect(
      setWindowsFiletime(path, invalid, 'win32', () => {
        throw Error('must not run')
      })
    ).toBe(false)
  expect(
    setWindowsFiletime(path, ticks, 'linux', () => {
      throw Error('must not run')
    })
  ).toBe(false)
})

test.skipIf(process.platform !== 'win32')(
  'reads a real Windows FILETIME without exposing the path',
  () => {
    const { mkdtempSync, rmSync, utimesSync, writeFileSync } =
      require('node:fs') as typeof import('node:fs')
    const { tmpdir } = require('node:os') as typeof import('node:os')
    const { join } = require('node:path') as typeof import('node:path')
    const dir = mkdtempSync(join(tmpdir(), 'bun-native-filetime-'))
    try {
      const path = join(dir, 'file with spaces.txt')
      writeFileSync(path, 'fixture')
      const expectedMs = 1_700_000_000_000
      utimesSync(path, new Date(expectedMs), new Date(expectedMs))
      let subprocess:
        | {
            success: boolean
            exitCode: number | null
            signalCode: string | null
            stdoutBytes: number
            milestones: string[]
          }
        | { threw: true }
        | undefined
      const start = performance.now()
      const ticks = windowsFiletimeEvidence(path, 'win32', (command, env) => {
        try {
          const result = runFiletimeEvidence(command, env)
          subprocess = {
            success: result.success,
            exitCode: result.exitCode,
            signalCode: result.signalCode === undefined ? null : String(result.signalCode),
            stdoutBytes: result.stdout.length,
            milestones: Buffer.from(result.stderr)
              .toString()
              .split(/\r?\n/)
              .filter((line) =>
                ['BN_FILETIME_STARTED', 'BN_FILETIME_TYPE_READY', 'BN_FILETIME_READ_DONE'].includes(
                  line
                )
              ),
          }
          return result
        } catch (error) {
          subprocess = { threw: true }
          throw error
        }
      })
      if (ticks === null)
        console.error('FILETIME subprocess evidence', {
          subprocess,
          elapsedMs: performance.now() - start,
        })
      expect(ticks).not.toBeNull()
      const actualMs = (BigInt(ticks!) - 116_444_736_000_000_000n) / 10_000n
      expect(actualMs).toBe(BigInt(expectedMs))
    } finally {
      rmSync(dir, { recursive: true, force: true })
    }
  },
  30_000
)
