import { numberOfDFGCompiles, optimizeNextInvocation } from 'bun:jsc'

function hot(value: number) {
  return (value + 1) | 0
}
let sum = 0
for (let index = 0; index < 20_000; index++) sum += hot(index)
optimizeNextInvocation(hot)
for (let index = 0; index < 200_000; index++) sum += hot(index)
const compiles = numberOfDFGCompiles(hot)
if (compiles < 1 || sum !== 20_200_110_000) throw new Error('DFG compilation control failed')
console.log(JSON.stringify({ compiles, sum }))
