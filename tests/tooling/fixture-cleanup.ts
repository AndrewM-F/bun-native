import { rm } from 'node:fs/promises'

/**
 * A just-run executable can briefly remain locked on Windows. Retry only
 * EBUSY and EPERM there, for at most two seconds; all other cleanup errors and
 * locks that persist beyond the bound still fail the test.
 */
export async function removeFixture(directory: string): Promise<void> {
  for (let attempt = 0; ; attempt++) {
    try {
      await rm(directory, { recursive: true, force: true })
      return
    } catch (error) {
      const code = (error as NodeJS.ErrnoException).code
      if (process.platform !== 'win32' || (code !== 'EBUSY' && code !== 'EPERM') || attempt === 19)
        throw error
      await Bun.sleep(100)
    }
  }
}
