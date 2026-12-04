import { readFileSync } from 'node:fs'
import { isAbsolute } from 'node:path'
import { decodePng, type DecodedPng } from '../../tests/native/png.ts'
import type { PixelRegion } from './pixel-observer.ts'

/** Capture one previously verified owned Quartz window; duration includes decoding. */
export function captureWindow(id: number, path: string) {
  if (!Number.isSafeInteger(id) || id < 1 || !isAbsolute(path))
    throw new Error('A bounded window id and absolute output path are required')
  const started = performance.now()
  const response = Bun.spawnSync(['screencapture', '-x', '-o', `-l${id}`, path], {
    stdout: 'pipe',
    stderr: 'pipe',
    timeout: 10_000,
  })
  if (response.exitCode !== 0)
    throw new Error('Owned window capture failed: ' + response.stderr.toString())
  return { image: decodePng(readFileSync(path)), durationMs: performance.now() - started }
}

/** Convert the fixed fixture label rectangle from content points to capture pixels. */
export function labelRegion(
  image: DecodedPng,
  frame: { width: number; height: number; contentTop: number; contentLeft: number }
): PixelRegion {
  if (
    ![frame.width, frame.height, frame.contentTop, frame.contentLeft].every(Number.isFinite) ||
    frame.width <= 0 ||
    frame.height <= 0 ||
    frame.contentTop < 0 ||
    frame.contentLeft < 0
  )
    throw new Error('Invalid window geometry')
  const scale = image.width / frame.width
  if (scale < 1 || Math.abs(image.height - frame.height * scale) > 1)
    throw new Error('Capture dimensions do not match the window frame')
  const region = {
    x: Math.round((frame.contentLeft + 8) * scale),
    y: Math.round((frame.contentTop + 12) * scale),
    width: Math.round(160 * scale),
    height: Math.round(28 * scale),
  }
  if (region.x + region.width > image.width || region.y + region.height > image.height)
    throw new Error('Fixture label region is outside the capture')
  return region
}
