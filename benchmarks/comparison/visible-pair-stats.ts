import { describe, median } from './stats.ts'

export type VisiblePair = { native: number; electrobun: number }

/** Balanced AB/BA pairs preserve adjacent fresh-process comparisons. */
export function visiblePairOrder(
  pair: number
): readonly ['native', 'electrobun'] | readonly ['electrobun', 'native'] {
  if (!Number.isSafeInteger(pair) || pair < 0) throw new Error('Invalid pair index')
  return pair % 2 === 0 ? ['native', 'electrobun'] : ['electrobun', 'native']
}

/** Resample whole pairs, preserving their shared runner conditions. */
export function visiblePairSummary(pairs: readonly VisiblePair[]) {
  if (
    pairs.length < 3 ||
    pairs.some(
      (p) =>
        !Number.isFinite(p.native) ||
        p.native <= 0 ||
        !Number.isFinite(p.electrobun) ||
        p.electrobun <= 0
    )
  )
    throw new Error('At least three complete pairs with positive finite timings are required')
  const ratios = pairs.map((p) => p.native / p.electrobun)
  let seed = 677
  const bootstraps: number[] = []
  for (let i = 0; i < 2000; i++) {
    const draw: number[] = []
    for (let j = 0; j < ratios.length; j++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
      draw.push(ratios[Math.floor((seed / 4294967296) * ratios.length)]!)
    }
    bootstraps.push(median(draw)!)
  }
  bootstraps.sort((a, b) => a - b)
  return {
    native: describe(pairs.map((p) => p.native)),
    electrobun: describe(pairs.map((p) => p.electrobun)),
    pairedRatio: {
      median: median(ratios),
      low: bootstraps[49],
      high: bootstraps[1950],
      confidence: 0.95,
      resamples: 2000,
      seed: 677,
      method: 'percentile bootstrap of paired timing ratios',
    },
  }
}
