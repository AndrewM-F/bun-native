/** Analyze owned-tree samples; values are sampled observations, not whole-system costs. */
export type ProcessSample = {
  pid: number
  parent: number
  created: string
  rssBytes: number
  userNs: string
  systemNs: string
}
export type Sample = {
  phase: 'idle' | 'interaction'
  monotonicNs: string
  processes: ProcessSample[]
}
export type Identity = { pid: number; created: string }
export type PhaseSummary =
  | { status: 'incomplete'; reason: string }
  | {
      status: 'observed'
      samples: number
      durationNs: string
      sampledPeakTreeRssBytes: number
      observedCpuNs: string
    }

const nonnegative = /^(0|[1-9][0-9]*)$/
function integer(value: string) {
  if (!nonnegative.test(value)) throw new Error('Invalid counter')
  return BigInt(value)
}
function key(row: Identity) {
  return `${row.pid}:${row.created}`
}

export function summarizeOwnedResources(samples: Sample[], launcher: Identity, host: Identity) {
  if (samples.length > 256) throw new Error('Too many samples')
  let lastTime = -1n
  let interactionStarted = false
  const previousCounters = new Map<string, [bigint, bigint]>()
  const analyzed = samples.map((sample) => {
    const at = integer(sample.monotonicNs)
    if (at <= lastTime) throw new Error('Sample timestamps are not increasing')
    lastTime = at
    if (!['idle', 'interaction'].includes(sample.phase)) throw new Error('Invalid phase')
    if (sample.phase === 'interaction') interactionStarted = true
    else if (interactionStarted) throw new Error('Sample phases are not ordered')
    if (!Array.isArray(sample.processes) || sample.processes.length > 128)
      throw new Error('Invalid process count')
    const rows = new Map<number, ProcessSample>()
    for (const row of sample.processes) {
      if (
        !Number.isSafeInteger(row.pid) ||
        row.pid <= 0 ||
        !Number.isSafeInteger(row.parent) ||
        row.parent < 0 ||
        !/^\d+:\d+$/.test(row.created) ||
        rows.has(row.pid) ||
        !Number.isSafeInteger(row.rssBytes) ||
        row.rssBytes < 0
      )
        throw new Error('Invalid or duplicated process identity')
      const user = integer(row.userNs)
      const system = integer(row.systemNs)
      const previous = previousCounters.get(key(row))
      if (previous && (user < previous[0] || system < previous[1]))
        throw new Error('CPU counter regressed')
      previousCounters.set(key(row), [user, system])
      rows.set(row.pid, row)
    }
    if (
      key(rows.get(launcher.pid) ?? { pid: 0, created: '' }) !== key(launcher) ||
      key(rows.get(host.pid) ?? { pid: 0, created: '' }) !== key(host)
    )
      throw new Error('Owned launcher or host identity changed')
    const owned = new Set([launcher.pid])
    let previousSize = 0
    while (previousSize !== owned.size) {
      previousSize = owned.size
      for (const row of rows.values()) if (owned.has(row.parent)) owned.add(row.pid)
    }
    if (!owned.has(host.pid) || owned.size !== rows.size)
      throw new Error('Unowned process in sample')
    const rss = [...rows.values()].reduce((sum, row) => sum + row.rssBytes, 0)
    if (!Number.isSafeInteger(rss)) throw new Error('RSS total exceeds safe integer range')
    return { phase: sample.phase, at, rows, rss }
  })
  const phases = {} as Record<'idle' | 'interaction', PhaseSummary>
  for (const phase of ['idle', 'interaction'] as const) {
    const records = analyzed.filter((sample) => sample.phase === phase)
    if (records.length < 2) {
      phases[phase] = { status: 'incomplete', reason: 'fewer than two samples' }
      continue
    }
    const first = records[0]!
    const last = records.at(-1)!
    if (
      records.some(
        (record, index) => index > 0 && record.at - records[index - 1]!.at > 500_000_000n
      )
    ) {
      phases[phase] = { status: 'incomplete', reason: 'sampling gap exceeded 500 ms' }
      continue
    }
    const identitySet = (record: typeof first) =>
      [...record.rows.values()].map(key).sort().join(',')
    if (records.some((record) => identitySet(record) !== identitySet(first))) {
      phases[phase] = { status: 'incomplete', reason: 'owned process set changed' }
      continue
    }
    let delta = 0n
    for (const [pid, initial] of first.rows) {
      let previousUser = integer(initial.userNs)
      let previousSystem = integer(initial.systemNs)
      for (const sample of records.slice(1)) {
        const row = sample.rows.get(pid)!
        const user = integer(row.userNs)
        const system = integer(row.systemNs)
        if (user < previousUser || system < previousSystem) throw new Error('CPU counter regressed')
        previousUser = user
        previousSystem = system
      }
      delta += previousUser - integer(initial.userNs) + previousSystem - integer(initial.systemNs)
    }
    phases[phase] = {
      status: 'observed',
      samples: records.length,
      durationNs: (last.at - first.at).toString(),
      sampledPeakTreeRssBytes: Math.max(...records.map((record) => record.rss)),
      observedCpuNs: delta.toString(),
    }
  }
  return {
    scope:
      'Owned descendants sampled at intervals; short-lived children may be missed. WebKit XPC helpers are unattributed.',
    helperRssBytes: null,
    helperCpuNs: null,
    phases,
  }
}
