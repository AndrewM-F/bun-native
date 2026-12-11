import { expect, test } from 'bun:test'
import { matchesVoiceOverField } from './screen-reader-cursor'

const make = () => ({
  system: {
    frontmostPid: 123,
    focusedPid: 0,
    focusedAppError: -25204,
    fixture: {
      pid: 123,
      element: { role: 'AXTextField', value: 'typed', position: [20, 30], size: [100, 40] },
    },
  },
  cursor: '20, 30, 120, 70',
})
test('matches independently observed owner, field and cursor without claiming system AX availability', () => {
  expect(matchesVoiceOverField(make(), 'fixture', 123, 'typed')).toBe(true)
})
test('rejects other frontmost apps, mismatched fields and cursor geometry', () => {
  const other = make()
  other.system.frontmostPid = 9
  expect(matchesVoiceOverField(other, 'fixture', 123, 'typed')).toBe(false)
  const value = make()
  value.system.fixture.element.value = 'other'
  expect(matchesVoiceOverField(value, 'fixture', 123, 'typed')).toBe(false)
  const bounds = make()
  bounds.cursor = '20, 30, 220, 70'
  expect(matchesVoiceOverField(bounds, 'fixture', 123, 'typed')).toBe(false)
  const missing = make()
  missing.cursor = 'missing value'
  expect(matchesVoiceOverField(missing, 'fixture', 123, 'typed')).toBe(false)
})
