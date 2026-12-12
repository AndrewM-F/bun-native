import { expect, test } from 'bun:test'
import { resourceTrials } from './visible-resource-plan.ts'

test('shuffled paired workload retains both balanced orders for each system', () => {
  const plan = resourceTrials(4, () => 0)
  expect(plan).toHaveLength(16)
  for (const variant of ['native', 'reference'] as const) {
    const items = plan.filter((trial) => trial.variant === variant)
    expect(items.filter((_, i) => i % 2 === 0 && items[i]!.sampled)).toHaveLength(2)
    for (let i = 0; i < items.length; i += 2) {
      expect(items[i]!.pair).toBe(items[i + 1]!.pair)
      expect(items[i]!.sampled).not.toBe(items[i + 1]!.sampled)
    }
  }
})
test('invalid sizes and random draws fail closed', () => {
  expect(() => resourceTrials(3, () => 0)).toThrow()
  expect(() => resourceTrials(4, (upper) => upper)).toThrow()
})
