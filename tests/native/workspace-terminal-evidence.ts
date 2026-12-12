import { readFileSync } from 'node:fs'

type Element = {
  kind: string
  text?: string
  placeholder?: string
  disabled?: boolean
  value?: string
  style?: { color?: number; background?: number }
}
type RenderedNode = { node_id: number; element: Element; children: number[] }
export type Bounds = [number, number, number, number]
type Layout = {
  status: string
  viewport: [number, number]
  scale_factor: number
  focused_node_id?: number | null
  nodes?: { node_id: number; bounds: Bounds; ancestor_clip: Bounds }[]
}
export type Frame = { revision: number; nodes: RenderedNode[]; layout: Layout }

/** The newest painted tree and the newest painted geometry for the window. */
export function latestFrame(log: string, nonce: string): Frame | undefined {
  let rendered: { tree_revision: number; nodes?: RenderedNode[] } | undefined
  let layout: Layout | undefined
  const text = readFileSync(log, 'utf8')
  // The host may be appending the last JSONL record while this poll reads it.
  for (const line of text.slice(0, text.lastIndexOf('\n') + 1).split('\n')) {
    if (!line) continue
    const record = JSON.parse(line) as {
      nonce?: string
      type?: string
      stage?: string
      tree_revision?: number
      nodes?: RenderedNode[]
      layout?: Layout
    }
    if (record.nonce !== nonce || record.stage !== 'native-paint') continue
    if (record.type === 'rendered') rendered = record as typeof rendered
    if (record.type === 'layout') layout = record.layout
  }
  if (!rendered?.nodes || layout?.status !== 'complete') return undefined
  return { revision: rendered.tree_revision, nodes: rendered.nodes, layout }
}
