import type { DecodedPng } from '../../tests/native/png.ts'

export type PixelRegion = Readonly<{ x: number; y: number; width: number; height: number }>

function validate(image: DecodedPng, reference: DecodedPng, region: PixelRegion) {
  if (image.width !== reference.width || image.height !== reference.height)
    throw new Error('Capture dimensions changed')
  if (
    ![region.x, region.y, region.width, region.height].every(Number.isSafeInteger) ||
    region.x < 0 ||
    region.y < 0 ||
    region.width < 1 ||
    region.height < 1 ||
    region.width * region.height > 1_000_000 ||
    region.x + region.width > image.width ||
    region.y + region.height > image.height
  )
    throw new Error('Pixel region is outside the capture')
}

/** Normalized absolute RGB difference, on the entire bounded label region. */
export function pixelDistance(a: DecodedPng, b: DecodedPng, region: PixelRegion) {
  validate(b, a, region)
  let sum = 0
  for (let y = region.y; y < region.y + region.height; y++)
    for (let x = region.x; x < region.x + region.width; x++) {
      const first = a.rgb(x, y)
      const second = b.rgb(x, y)
      sum += Math.abs(((first >> 16) & 255) - ((second >> 16) & 255))
      sum += Math.abs(((first >> 8) & 255) - ((second >> 8) & 255))
      sum += Math.abs((first & 255) - (second & 255))
    }
  return sum / (region.width * region.height * 765)
}

/** Refuse ambiguous captures; the reference images belong to this same fixture. */
export function calibratePixels(
  initial: DecodedPng,
  repeat: DecodedPng,
  clicked: DecodedPng,
  region: PixelRegion
) {
  const noise = pixelDistance(initial, repeat, region)
  const separation = Math.min(
    pixelDistance(initial, clicked, region),
    pixelDistance(repeat, clicked, region)
  )
  if (separation <= Math.max(0.002, noise * 4))
    throw new Error('Reference images do not distinguish the clicked label')
  const tolerance = Math.max(noise * 2 + 0.001, separation / 4)
  return {
    noise,
    separation,
    classify(image: DecodedPng) {
      const before = Math.min(
        pixelDistance(initial, image, region),
        pixelDistance(repeat, image, region)
      )
      const after = pixelDistance(clicked, image, region)
      const state =
        before <= tolerance && after >= separation / 2
          ? 'initial'
          : after <= tolerance && before >= separation / 2
            ? 'clicked'
            : 'ambiguous'
      return { state, before, after }
    },
  }
}
