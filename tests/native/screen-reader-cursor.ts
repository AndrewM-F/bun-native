/** Correlate independent frontmost PID, owned AX field and VoiceOver cursor geometry. */
export function matchesVoiceOverField(
  snapshot: unknown,
  owner: 'fixture' | 'competitor',
  pid: number,
  value: string
): boolean {
  if (!snapshot || typeof snapshot !== 'object') return false
  const item = snapshot as { system?: Record<string, unknown>; cursor?: unknown }
  const system = item.system
  if (!system || system['frontmostPid'] !== pid || typeof item.cursor !== 'string') return false
  const application = system[owner] as
    | { pid?: unknown; element?: Record<string, unknown> }
    | undefined
  const field = application?.element
  if (application?.pid !== pid || field?.['role'] !== 'AXTextField' || field['value'] !== value)
    return false
  const position = field['position']
  const size = field['size']
  const parts = item.cursor.split(',').map((part) => part.trim())
  if (parts.some((part) => !/^-?\d+(?:\.\d+)?$/.test(part))) return false
  const cursor = parts.map(Number)
  if (
    !Array.isArray(position) ||
    !Array.isArray(size) ||
    position.length !== 2 ||
    size.length !== 2 ||
    cursor.length !== 4
  )
    return false
  if (
    ![...position, ...size].every(
      (coordinate) => typeof coordinate === 'number' && Number.isFinite(coordinate)
    )
  )
    return false
  const expected = [position[0], position[1], position[0] + size[0], position[1] + size[1]]
  return expected.every(
    (coordinate, index) =>
      typeof coordinate === 'number' &&
      Number.isFinite(coordinate) &&
      Number.isFinite(cursor[index]) &&
      Math.abs(coordinate - cursor[index]!) <= 3
  )
}
