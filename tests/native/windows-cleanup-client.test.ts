import { expect, jest, spyOn, test } from 'bun:test'
import {
  cleanupOwnedTree,
  cleanupRequest,
  cleanupResult,
  reportCleanup,
  windowsPowerShellPath,
} from '../../scripts/native/windows-cleanup.ts'

test('cleanup frames retain raw UTF-16 and reject unsafe targets', () => {
  const target = 'C:\\owned\\\ud800 & name'
  const frame = cleanupRequest(target, true)
  expect(frame.subarray(0, 8).toString()).toBe('BNCLEAN1')
  expect(frame[8]).toBe(1)
  expect(frame.readUInt32LE(9)).toBe(target.length)
  expect(frame.subarray(13)).toEqual(Buffer.from(target, 'utf16le'))
  expect(cleanupRequest('C:\\owned', false)[8]).toBe(0)
  for (const path of [
    '',
    'relative',
    '\\rooted-only',
    'C:\\',
    'C:\\sub\\..',
    'C:\\bad\0name',
    `C:\\${'x'.repeat(32_768)}`,
  ])
    expect(() => cleanupRequest(path, true)).toThrow('invalid cleanup target')
})

test('cleanup results require matching status and preserve native error codes', () => {
  expect(() => cleanupResult(0, '{"status":"removed"}', false)).not.toThrow()
  expect(() => cleanupResult(0, '{"status":"missing-ignored"}', true)).not.toThrow()
  expect(() => cleanupResult(0, '{"status":"missing-ignored"}', false)).toThrow()
  expect(() => cleanupResult(1, '{"status":"error","code":"EBUSY"}', true)).toThrow(
    expect.objectContaining({ code: 'EBUSY' })
  )
  for (const [status, value] of [
    [0, 'noise {"status":"removed"}'],
    [0, '{}'],
    [0, '{"status":"error","code":"ENOENT"}'],
    [1, '{"status":"removed"}'],
    [1, '{"status":"error","code":"unexpected"}'],
  ] as const)
    expect(() => cleanupResult(status, value, true)).toThrow('invalid cleanup result')
})

test('transport diagnostics do not mask native error codes', () => {
  expect(() => reportCleanup(1, '{"status":"error","code":"ENOENT"}', 'progress', false)).toThrow(
    expect.objectContaining({ code: 'ENOENT' })
  )
  expect(() => reportCleanup(1, '', 'bootstrap exception', false)).toThrow('bootstrap exception')
})

test('PowerShell path comes from one OS-loaded system module', () => {
  const module = 'D:\\Windows\\System32\\ntdll.dll'
  expect(windowsPowerShellPath({ sharedObjects: [module] })).toBe(
    'D:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'
  )
  for (const report of [
    {},
    { sharedObjects: [] },
    { sharedObjects: [module, module] },
    { sharedObjects: ['C:\\elsewhere\\ntdll.dll'] },
    { sharedObjects: ['relative\\System32\\ntdll.dll'] },
    { sharedObjects: ['C:\\Windows\\System32\\..\\System32\\ntdll.dll'] },
  ])
    expect(() => windowsPowerShellPath(report)).toThrow('Windows system directory unavailable')
})

test.if(process.platform === 'win32')('loaded system module is independent of SystemRoot', () => {
  const before = windowsPowerShellPath(process.report.getReport())
  const original = process.env['SystemRoot']
  try {
    process.env['SystemRoot'] = 'C:\\untrusted'
    expect(windowsPowerShellPath(process.report.getReport())).toBe(before)
  } finally {
    if (original === undefined) delete process.env['SystemRoot']
    else process.env['SystemRoot'] = original
  }
})

test('cleanup transport bounds output and passes assets as data', async () => {
  const report = spyOn(process.report, 'getReport').mockReturnValue({
    sharedObjects: ['C:\\Windows\\System32\\ntdll.dll'],
  } as never)
  let payload = ''
  let killed = 0
  let output = '{"status":"removed"}'
  const stream = (value: string) =>
    new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(value))
        controller.close()
      },
    })
  const spawn = spyOn(Bun, 'spawn').mockImplementation((() => ({
    stdin: { write: (value: string) => (payload = value), end() {} },
    stdout: stream(output),
    stderr: stream(''),
    exited: Promise.resolve(0),
    kill: () => killed++,
  })) as never)
  try {
    await cleanupOwnedTree('C:\\owned\\tree', true, Buffer.from('helper'), Buffer.from('assembly'))
    const sent = JSON.parse(payload) as Record<string, string>
    expect(Buffer.from(sent['helper']!, 'base64').toString()).toBe('helper')
    expect(Buffer.from(sent['assembly']!, 'base64').toString()).toBe('assembly')
    expect(Buffer.from(sent['request']!, 'base64').subarray(0, 8).toString()).toBe('BNCLEAN1')
    expect(spawn.mock.calls[0]![0][0]).toBe(
      'C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe'
    )
    output = 'x'.repeat(8193)
    await expect(
      cleanupOwnedTree('C:\\owned\\tree', true, Buffer.from('helper'), Buffer.from('assembly'))
    ).rejects.toThrow('cleanup output exceeded bound')
    await expect(
      cleanupOwnedTree('C:\\owned\\tree', true, Buffer.alloc(0), Buffer.from('x'))
    ).rejects.toThrow('invalid cleanup assets')
    expect(killed).toBe(2)
  } finally {
    spawn.mockRestore()
    report.mockRestore()
  }
})

test('cleanup timeout terminates a stalled bootstrap', async () => {
  jest.useFakeTimers()
  const report = spyOn(process.report, 'getReport').mockReturnValue({
    sharedObjects: ['C:\\Windows\\System32\\ntdll.dll'],
  } as never)
  let finish!: (code: number) => void
  const exited = new Promise<number>((resolve) => (finish = resolve))
  let killed = 0
  const stream = () =>
    new ReadableStream<Uint8Array>({
      start(controller) {
        controller.close()
      },
    })
  const spawn = spyOn(Bun, 'spawn').mockImplementation((() => ({
    stdin: { write() {}, end() {} },
    stdout: stream(),
    stderr: stream(),
    exited,
    kill: () => {
      killed++
      finish(1)
    },
  })) as never)
  try {
    const pending = cleanupOwnedTree('C:\\owned\\tree', true, Buffer.from('h'), Buffer.from('b'))
    const rejection = expect(pending).rejects.toThrow('invalid cleanup result')
    jest.advanceTimersByTime(35_000)
    await rejection
    expect(killed).toBe(2)
  } finally {
    spawn.mockRestore()
    report.mockRestore()
    jest.useRealTimers()
  }
})
