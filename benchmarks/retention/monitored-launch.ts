import { kernel32, ProcessTreeSampler } from '../comparison/windows-processes.ts'

if (process.platform !== 'win32' || process.argv.length < 3)
  throw new Error('Expected a Windows executable and its arguments')
const api = await kernel32()
const child = Bun.spawn(process.argv.slice(2), { stdout: 'inherit', stderr: 'inherit' })
const sampler = new ProcessTreeSampler(api, child.pid)
let exited = false
let samples = 0
let peakTreeBytes = 0
let peakApplicationBytes = 0
void child.exited.then(() => {
  exited = true
})
try {
  while (!exited) {
    const sample = sampler.sample()
    if (sample.total > 0) {
      samples++
      peakTreeBytes = Math.max(peakTreeBytes, sample.total)
      peakApplicationBytes = Math.max(peakApplicationBytes, sample.application)
    }
    await Promise.race([Bun.sleep(20), child.exited])
  }
  const exit = await child.exited
  if (samples === 0) throw new Error('No process-tree samples captured')
  console.log(JSON.stringify({ monitoredSamples: samples, peakTreeBytes, peakApplicationBytes }))
  process.exitCode = exit
} finally {
  sampler.close()
}
