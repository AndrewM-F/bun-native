import { readFileSync } from 'node:fs'
import { isAbsolute } from 'node:path'
import { decodePng, type DecodedPng } from '../../tests/native/png.ts'
import { pixelDistance, type PixelRegion } from './pixel-observer.ts'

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

/** Reject a blank label area before using it as an input baseline. */
export function labelHasContrast(image: DecodedPng, region: PixelRegion) {
  let dark = false
  let light = false
  for (let y = region.y; y < region.y + region.height; y++)
    for (let x = region.x; x < region.x + region.width; x++) {
      const color = image.rgb(x, y)
      const red = (color >> 16) & 255
      const green = (color >> 8) & 255
      const blue = color & 255
      if (red < 96 && green < 96 && blue < 96) dark = true
      if (red > 200 && green > 200 && blue > 200) light = true
    }
  return dark && light
}

/** The visible label must have settled before the timed input begins. */
export function stableLabel(a: DecodedPng, b: DecodedPng, region: PixelRegion) {
  const distance = pixelDistance(a, b, region)
  return {
    distance,
    stable: labelHasContrast(a, region) && labelHasContrast(b, region) && distance <= 0.002,
  }
}
