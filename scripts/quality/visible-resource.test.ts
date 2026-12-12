import { expect, test } from 'bun:test'
import { summarizeOwnedResources, type Sample } from './visible-resource'

const launcher = { pid: 1, created: '10:1' }
const host = { pid: 2, created: '10:2' }
function sample(phase: Sample['phase'], t: number, cpu: number): Sample {
  return {
    phase,
    monotonicNs: String(t),
    processes: [
      { ...launcher, parent: 0, rssBytes: 100, userNs: String(cpu), systemNs: '0' },
      { ...host, parent: 1, rssBytes: 200, userNs: String(cpu), systemNs: '0' },
    ],
  }
}
const baseline = () => [
  sample('idle', 1, 10),
  sample('idle', 2, 20),
  sample('interaction', 3, 30),
  sample('interaction', 4, 40),
]

test('separate phase totals use only observed owned processes', () => {
  const report = summarizeOwnedResources(baseline(), launcher, host)
  expect(report.phases.idle).toMatchObject({
    status: 'observed',
    sampledPeakTreeRssBytes: 300,
    observedCpuNs: '20',
  })
  expect(report.phases.interaction).toMatchObject({ status: 'observed', observedCpuNs: '20' })
  expect(report.helperCpuNs).toBeNull()
})
test('PID reuse and unrelated descendants fail closed', () => {
  const reused = baseline()
  reused[1]!.processes[1]!.created = '10:99'
  expect(() => summarizeOwnedResources(reused, launcher, host)).toThrow('identity changed')
  const foreign = baseline()
  foreign[0]!.processes[1]!.parent = 99
  expect(() => summarizeOwnedResources(foreign, launcher, host)).toThrow('Unowned')
})
test('process churn and insufficient samples are not complete results', () => {
  const churn = baseline()
  churn[1]!.processes.push({
    pid: 3,
    parent: 2,
    created: '11:1',
    rssBytes: 1,
    userNs: '0',
    systemNs: '0',
  })
  expect(summarizeOwnedResources(churn, launcher, host).phases.idle).toMatchObject({
    status: 'incomplete',
  })
  expect(summarizeOwnedResources(baseline().slice(0, 1), launcher, host).phases.idle).toMatchObject(
    { status: 'incomplete' }
  )
})
test('rejects regressing counters, duplicate identities and invalid timestamps', () => {
  const cpu = baseline()
  cpu[1]!.processes[1]!.userNs = '0'
  expect(() => summarizeOwnedResources(cpu, launcher, host)).toThrow('regressed')
  const duplicate = baseline()
  duplicate[0]!.processes.push(duplicate[0]!.processes[0]!)
  expect(() => summarizeOwnedResources(duplicate, launcher, host)).toThrow('duplicated')
  const clock = baseline()
  clock[1]!.monotonicNs = '1'
  expect(() => summarizeOwnedResources(clock, launcher, host)).toThrow('timestamps')
})

test('rejects cross-phase counter regression and phase reversal', () => {
  const regressed = baseline()
  regressed[2]!.processes[1]!.userNs = '1'
  expect(() => summarizeOwnedResources(regressed, launcher, host)).toThrow('regressed')
  const reversed = baseline()
  reversed[3]!.phase = 'idle'
  expect(() => summarizeOwnedResources(reversed, launcher, host)).toThrow('phases')
})

test('an observation gap invalidates the phase rather than hiding a missed peak', () => {
  const samples = baseline()
  samples[1]!.monotonicNs = '600000001'
  samples[2]!.monotonicNs = '600000002'
  samples[3]!.monotonicNs = '600000003'
  expect(summarizeOwnedResources(samples, launcher, host).phases.idle).toMatchObject({
    status: 'incomplete',
    reason: 'sampling gap exceeded 500 ms',
  })
})
