// Exercise the signed-template bundle with assets built for this CI run.
import { readFile } from 'node:fs/promises'
import { main } from '../../scripts/release-update.ts'

const [manifest, payload, output, keys, helper, bootstrap] = process.argv.slice(2)
if (!manifest || !payload || !output || !keys || !helper || !bootstrap)
  throw new Error('missing signed bundle fixture input')
await main(
  [
    'bundle',
    manifest,
    '--payload',
    payload,
    '--out',
    output,
    '--self-contained',
    '--key-set',
    keys,
  ],
  async () => ({ helper: await readFile(helper), bootstrap: await readFile(bootstrap) })
)
