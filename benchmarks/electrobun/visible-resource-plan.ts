export type ResourceTrial = { variant: 'native' | 'reference'; pair: number; sampled: boolean }

/** Each system gets an equal number of both sample orders, shuffled per run. */
export function resourceTrials(pairs: number, random: (upper: number) => number): ResourceTrial[] {
  if (!Number.isSafeInteger(pairs) || pairs < 4 || pairs > 20 || pairs % 2 !== 0)
    throw new Error('Resource comparison requires an even number of pairs from 4 to 20')
  const orders = Array.from({ length: pairs * 2 }, (_, i) => ({
    variant: (i < pairs ? 'reference' : 'native') as ResourceTrial['variant'],
    pair: i % pairs,
    sampledFirst: i % pairs < pairs / 2,
  }))
  for (let i = orders.length - 1; i > 0; i--) {
    const j = random(i + 1)
    if (!Number.isInteger(j) || j < 0 || j > i) throw new Error('Invalid random draw')
    ;[orders[i], orders[j]] = [orders[j]!, orders[i]!]
  }
  return orders.flatMap(({ variant, pair, sampledFirst }) => [
    { variant, pair, sampled: sampledFirst },
    { variant, pair, sampled: !sampledFirst },
  ])
}
