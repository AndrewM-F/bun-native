import { describe, expect, test } from 'bun:test'
import { calibratePixels, pixelDistance } from '../../benchmarks/comparison/pixel-observer.ts'
import {
  captureWindow,
  labelHasContrast,
  labelRegion,
  stableLabel,
} from '../../benchmarks/comparison/macos-pixels.ts'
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

  test('maps the label rectangle through window insets and capture scale', () => {
    const frame: DecodedPng = { width: 1280, height: 1360, rgb: () => 0 }
    expect(labelRegion(frame, { width: 640, height: 680, contentTop: 28, contentLeft: 0 })).toEqual(
      {
        x: 16,
        y: 80,
        width: 320,
        height: 56,
      }
    )
    expect(() =>
      labelRegion(frame, { width: 640, height: 600, contentTop: 28, contentLeft: 0 })
    ).toThrow('dimensions')
    expect(() =>
      labelRegion(frame, { width: 640, height: 680, contentTop: -1, contentLeft: 0 })
    ).toThrow('geometry')
    const small: DecodedPng = { width: 160, height: 100, rgb: () => 0 }
    expect(() =>
      labelRegion(small, { width: 160, height: 100, contentTop: 0, contentLeft: 0 })
    ).toThrow('outside')
  })

  test('rejects invalid window captures before launching a native helper', () => {
    expect(() => captureWindow(0, '/absolute.png')).toThrow('window id')
    expect(() => captureWindow(1, 'relative.png')).toThrow('absolute output path')
    expect(() => captureWindow(Number.NaN, '/absolute.png')).toThrow('window id')
  })

  test('rejects blank label pixels before calibration', () => {
    expect(labelHasContrast(image([0xffffff, 0xffffff, 0xffffff, 0xffffff]), region)).toBe(false)
    expect(labelHasContrast(image([0xffffff, 0, 0xffffff, 0xffffff]), region)).toBe(true)
    const blank = image([0xffffff, 0xffffff, 0xffffff, 0xffffff])
    const initial = image([0xffffff, 0, 0xffffff, 0xffffff])
    const changed = image([0xffffff, 0xffffff, 0, 0xffffff])
    expect(stableLabel(blank, initial, region).stable).toBe(false)
    expect(stableLabel(initial, initial, region).stable).toBe(true)
    expect(stableLabel(initial, changed, region).stable).toBe(false)
  })
})
