import { expect, test } from 'bun:test'
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { DragSource } from '../native/drag-source.ts'

test.skipIf(process.platform === 'win32')(
  'source markers retain counts but no file paths',
  async () => {
    const directory = mkdtempSync(join(tmpdir(), 'drag-trace-'))
    const executable = join(directory, 'source')
    const trace = join(directory, 'trace')
    const previous = process.env['BN_DRAG_SOURCE_TRACE']
    writeFileSync(
      executable,
      '#!/bin/sh\nwhile IFS= read -r line; do printf "{\\"offered\\":1}\\n"; done\n'
    )
    chmodSync(executable, 0o700)
    process.env['BN_DRAG_SOURCE_TRACE'] = trace
    try {
      const source = new DragSource(executable)
      await source.send('offer files ' + JSON.stringify(['/private/example', '/private/other']))
      await source.close()
      const lines = readFileSync(trace, 'utf8').trim().split('\n')
      expect(lines).toHaveLength(2)
      expect(lines[0]).toMatch(/^\d+ \d+ start offer_files 2$/)
      expect(lines[1]).toMatch(/^\d+ \d+ finish offer_files 2$/)
      expect(lines.join('\n')).not.toContain('/private')
    } finally {
      if (previous === undefined) delete process.env['BN_DRAG_SOURCE_TRACE']
      else process.env['BN_DRAG_SOURCE_TRACE'] = previous
      rmSync(directory, { recursive: true, force: true })
    }
  }
)
