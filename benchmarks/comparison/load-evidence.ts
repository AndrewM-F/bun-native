import { appendFileSync } from 'node:fs'

/** Retain the pre-launch observation even if the controller never finishes. */
export function recordLoad(
  path: string,
  observations: Record<string, string>,
  name: string,
  measure: () => string
): void {
  const load = measure()
  appendFileSync(path, JSON.stringify({ name, load }) + '\n')
  observations[name] = load
}
