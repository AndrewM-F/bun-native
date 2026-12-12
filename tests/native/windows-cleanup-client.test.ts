import { expect, test } from 'bun:test'
import {
  cleanupRequest,
  cleanupResult,
  reportCleanup,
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
