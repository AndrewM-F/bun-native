import { readFileSync, statSync, writeFileSync } from 'node:fs'
import { summarizeOwnedResources, type Sample } from './visible-resource'
const [log, rootId, hostId, output] = process.argv.slice(2)
if (!log || !rootId || !hostId || !output)
  throw new Error('Expected sample log, identities and output')
if (statSync(log).size > 8 * 1024 * 1024) throw new Error('Sample log exceeds limit')
const samples = readFileSync(log, 'utf8')
  .trim()
  .split('\n')
  .map((line) => JSON.parse(line) as Sample)
const result = summarizeOwnedResources(samples, JSON.parse(rootId), JSON.parse(hostId))
writeFileSync(output, JSON.stringify(result, null, 2) + '\n')
console.log(JSON.stringify(result))
