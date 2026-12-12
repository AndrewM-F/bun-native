import { createApplication } from '@bun-native/core'
import { writeFile } from 'node:fs/promises'

const [host, output] = process.argv.slice(2)
if (!host || !output) throw new Error('expected host and output path')
const entry = performance.now()
const app = await createApplication({ executable: host, requestTimeoutMs: 10_000 })
const ready = performance.now()
const phases = { ...app.launchPhases }
await app.shutdown()
await app.closed
await writeFile(output, JSON.stringify({ entry, ready, phases, bun: Bun.revision }) + '\n')
