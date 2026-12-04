import { describe, expect, test } from 'bun:test'
import { inputControl } from '../../benchmarks/electrobun/app/src/bun/input-control.ts'

describe('Electrobun visible input control', () => {
  test('requires one observed click and the correct nonce', () => {
    const control = inputControl('nonce', false)
    expect(control.finish('nonce')).toBeUndefined()
    expect(control.status('wrong')).toBeUndefined()
    expect(control.status('nonce')).toEqual({
      ready: false,
      clicks: 0,
      label: 'Initial',
      finished: false,
    })
    expect(control.click('nonce', 'Clicked')).toBe(false)
    expect(control.ready('wrong', 'Initial')).toBe(false)
    expect(control.ready('nonce', 'Initial')).toBe(true)
    expect(control.ready('nonce', 'Initial')).toBe(false)
    expect(control.click('wrong', 'Clicked')).toBe(false)
    expect(control.click('nonce', 'wrong')).toBe(false)
    expect(control.click('nonce', 'Clicked')).toBe(true)
    expect(control.finish('wrong')).toBeUndefined()
    expect(control.finish('nonce')).toEqual({ clicks: 1, label: 'Clicked', calibration: false })
    expect(control.finish('nonce')).toBeUndefined()
    expect(control.click('nonce', 'Clicked')).toBe(false)
  })

  test('rejects duplicate clicks and supports a no-click visual calibration', () => {
    const control = inputControl('nonce', false)
    control.ready('nonce', 'Initial')
    control.click('nonce', 'Clicked')
    control.click('nonce', 'Clicked')
    expect(control.finish('nonce')).toBeUndefined()
    const calibration = inputControl('nonce', true)
    expect(calibration.finish('nonce')).toBeUndefined()
    expect(calibration.ready('nonce', 'Clicked')).toBe(true)
    expect(calibration.finish('nonce')).toEqual({
      clicks: 0,
      label: 'Clicked',
      calibration: true,
    })
  })
})
