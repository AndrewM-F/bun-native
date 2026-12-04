import { expect, test } from 'bun:test'
import {
  visiblePairOrder,
  visiblePairSummary,
} from '../../benchmarks/comparison/visible-pair-stats.ts'

test('visible input trials balance order and retain pair relationships', () => {
  expect([0, 1, 2, 3].map(visiblePairOrder)).toEqual([
    ['native', 'electrobun'],
    ['electrobun', 'native'],
    ['native', 'electrobun'],
    ['electrobun', 'native'],
  ])
  const pairs = [
    { native: 2, electrobun: 1 },
    { native: 20, electrobun: 10 },
    { native: 200, electrobun: 100 },
  ]
  const result = visiblePairSummary(pairs)
  expect(result.pairedRatio.median).toBe(2)
  expect(result.pairedRatio.low).toBe(2)
  expect(result.pairedRatio.high).toBe(2)
  expect(visiblePairSummary(pairs)).toEqual(result)
  expect(() => visiblePairSummary(pairs.slice(1))).toThrow()
  expect(() => visiblePairSummary([...pairs, { native: 1, electrobun: 0 }])).toThrow()
  expect(() => visiblePairOrder(-1)).toThrow()
})
