/** Diagnostic positive target. It intentionally perturbs liveness and is not a benchmark. */
import * as jsc from 'bun:jsc'

const mode = process.env['BN_TRACE_COVERAGE_MODE']
if (mode !== 'development' && mode !== 'aot' && mode !== 'compiled-jit-diagnostic')
  throw new Error('Expected an explicit execution mode')

const pin = { marker: 'collector coverage' }
const owner = globalThis as typeof globalThis & { __collectorCoveragePin?: typeof pin }
owner.__collectorCoveragePin = pin
const weak = process.env['BN_TRACE_WEAKREF_COVERAGE'] === '1' ? new WeakRef(pin) : undefined
const edgeOwner = Array.from({ length: 64 }, (_, index) => ({ index }))
const edgeGlobal = globalThis as typeof globalThis & { __collectorEdgeOwner?: typeof edgeOwner }
edgeGlobal.__collectorEdgeOwner = edgeOwner

function address(value: object) {
  const description = jsc.jscDescribe(value)
  const match = /: (0x[0-9a-f]+)/i.exec(description)
  if (!match?.[1]) throw new Error('JSC did not report a cell address')
  return `0x${BigInt(match[1]).toString(16)}`
}

// Taking the address before collection is deliberate instrumentation. It can
// itself change liveness and must not be interpreted as a production root.
const before = address(pin)
const weakAddress = weak ? address(weak) : undefined
const edgeOwnerAddress = address(edgeOwner)
const edgeTargets = edgeOwner.map(address)
Bun.gc(true)
const after = address(pin)
if (
  owner.__collectorCoveragePin !== pin ||
  before !== after ||
  pin.marker !== 'collector coverage'
) {
  throw new Error('Positive target changed or was not retained')
}
if (weak && weak.deref() !== pin) throw new Error('WeakRef coverage target changed')
if (edgeGlobal.__collectorEdgeOwner !== edgeOwner || edgeOwner.length !== 64)
  throw new Error('Fast-edge positive owner changed')
console.log(
  JSON.stringify({
    mode,
    revision: Bun.revision,
    pid: process.pid,
    before,
    after,
    weakAddress,
    edgeOwnerAddress,
    edgeTargets,
  })
)
