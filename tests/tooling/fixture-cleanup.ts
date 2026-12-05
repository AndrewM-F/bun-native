import { rm } from 'node:fs/promises'

/**
 * A just-run executable can briefly remain locked on Windows. Retry only
 * EBUSY and EPERM there, for at most two seconds; all other cleanup errors and
 * locks that persist beyond the bound still fail the test.
 */
export async function removeFixture(
  directory: string,
  {
    platform = process.platform,
    remove = () => rm(directory, { recursive: true, force: true }),
    sleep = Bun.sleep,
  }: {
    platform?: string
    remove?: () => Promise<void>
    sleep?: (milliseconds: number) => Promise<unknown>
  } = {}
): Promise<void> {
  for (let attempt = 0; ; attempt++) {
    try {
      await remove()
      return
    } catch (error) {
      const code = (error as NodeJS.ErrnoException).code
      if (platform !== 'win32' || (code !== 'EBUSY' && code !== 'EPERM') || attempt === 19)
        throw error
      await sleep(100)
    }
  }
}
