import { appendFileSync } from 'node:fs'

/** Retain the pre-launch observation even if the controller never finishes. */
export function recordLoad(path: string, name: string, load: string): void {
  appendFileSync(path, JSON.stringify({ name, load }) + '\n')
}
