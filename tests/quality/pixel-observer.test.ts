import { describe, expect, test } from 'bun:test'
import { calibratePixels, pixelDistance } from '../../benchmarks/comparison/pixel-observer.ts'
import type { DecodedPng } from '../native/png.ts'

function image(values: number[]): DecodedPng {
  return { width: values.length, height: 1, rgb: (x) => values[x]! }
}

describe('visible input pixel calibration', () => {
  const region = { x: 0, y: 0, width: 4, height: 1 }
  test('distinguishes calibrated states and refuses intermediate pixels', () => {
    const before = image([0, 0, 0, 0])
    const after = image([0xffffff, 0xffffff, 0xffffff, 0xffffff])
    const observer = calibratePixels(before, before, after, region)
    expect(observer.classify(before).state).toBe('initial')
    expect(observer.classify(after).state).toBe('clicked')
    expect(observer.classify(image([0xffffff, 0xffffff, 0, 0])).state).toBe('ambiguous')
  })

  test('rejects indistinguishable, noisy, resized and out-of-bounds references', () => {
    const dark = image([0, 0, 0, 0])
    const light = image([0xffffff, 0xffffff, 0xffffff, 0xffffff])
    expect(() => calibratePixels(dark, dark, dark, region)).toThrow('do not distinguish')
    expect(() => calibratePixels(dark, light, light, region)).toThrow('do not distinguish')
    expect(() => pixelDistance(dark, image([0]), region)).toThrow('dimensions')
    expect(() => pixelDistance(dark, dark, { ...region, x: 1 })).toThrow('outside')
  })
})
