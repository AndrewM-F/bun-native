import { expect, test } from 'bun:test'
import { removeFixture } from './fixture-cleanup.ts'

function failure(code: string): NodeJS.ErrnoException {
  return Object.assign(new Error(code), { code })
}

test('fixture cleanup retries transient Windows locks and stops after success', async () => {
  const errors = [failure('EBUSY'), failure('EPERM')]
  const waits: number[] = []
  let attempts = 0
  await removeFixture('unused', {
    platform: 'win32',
    remove: async () => {
      const error = errors[attempts++]
      if (error) throw error
    },
    sleep: async (milliseconds) => {
      waits.push(milliseconds)
    },
  })
  expect(attempts).toBe(3)
  expect(waits).toEqual([100, 100])
})

test('fixture cleanup propagates persistent locks and unrelated errors', async () => {
  for (const [platform, code, expectedAttempts] of [
    ['win32', 'EBUSY', 20],
    ['win32', 'EACCES', 1],
    ['linux', 'EBUSY', 1],
  ] as const) {
    const error = failure(code)
    let attempts = 0
    let waits = 0
    await expect(
      removeFixture('unused', {
        platform,
        remove: async () => {
          attempts++
          throw error
        },
        sleep: async () => {
          waits++
        },
      })
    ).rejects.toBe(error)
    expect(attempts).toBe(expectedAttempts)
    expect(waits).toBe(expectedAttempts - 1)
  }
})
