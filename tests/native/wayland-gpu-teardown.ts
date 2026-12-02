/** Exercise cached GPU resources through clean Wayland host shutdown. */
import { NativeHost } from '@bun-native/runtime'
import assert from 'node:assert/strict'
import { statSync, writeFileSync } from 'node:fs'
import { isAbsolute, join } from 'node:path'

const output = process.env['BUN_NATIVE_WAYLAND_GPU_EVIDENCE']
const executable = process.env['BUN_NATIVE_HOST']
const mode = process.env['BUN_NATIVE_WAYLAND_MODE']
if (
  !output ||
  !isAbsolute(output) ||
  !statSync(output).isDirectory() ||
  !executable ||
  !isAbsolute(executable) ||
  (mode !== 'development' && mode !== 'aot') ||
  !process.env['WAYLAND_DISPLAY'] ||
  !process.env['SWAYSOCK'] ||
  process.env['DISPLAY']
)
  throw new Error('An owned Wayland compositor, host, mode and evidence directory are required')

const host = await NativeHost.launch({ executable })
const closed = new Set<number>()
const events = (async () => {
  for await (const event of host) if (event.type === 'closed') closed.add(event.window_id)
})()
for (let windowId = 1; windowId <= 3; windowId++) {
  const rootId = windowId * 2 - 1
  const nodeId = rootId + 1
  await host.send({
    type: 'open',
    window_id: windowId,
    root_id: rootId,
    title: 'Wayland GPU teardown',
    width: 320,
    height: 240,
  })
  const applied = await host.send({
    type: 'batch',
    window_id: windowId,
    base_revision: 0,
    operations: [
      { type: 'create', node_id: nodeId, element: { kind: 'text', text: 'GPU teardown' } },
      { type: 'insert', parent_id: rootId, child_id: nodeId, index: 0 },
    ],
  })
  assert.equal(applied.tree_revision, 1)
  await host.send({ type: 'close', window_id: windowId })
  const deadline = performance.now() + 5_000
  while (!closed.has(windowId) && performance.now() < deadline) await Bun.sleep(1)
  assert(closed.has(windowId), `Window ${windowId} did not close`)
}
await host.shutdown()
assert.equal(await host.exited, 0, 'Wayland host must exit cleanly after GPU teardown')
await events
writeFileSync(join(output, 'wayland-gpu-teardown.json'), JSON.stringify({ mode, windows: 3 }))
