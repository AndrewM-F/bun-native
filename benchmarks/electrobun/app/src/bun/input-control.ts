/** Isolated loopback control for the externally observed input scenario. */
export function inputControl(nonce: string, calibration: boolean) {
  if (!nonce) throw new Error('Input control requires a nonce')
  let clicks = 0
  let label = calibration ? 'Clicked' : 'Initial'
  let finished = false
  return {
    click(token: string | null, next: string) {
      if (token !== nonce || finished || next !== 'Clicked') return false
      clicks++
      label = next
      return true
    },
    finish(token: string | null) {
      if (token !== nonce || finished || clicks !== (calibration ? 0 : 1) || label !== 'Clicked')
        return undefined
      finished = true
      return { clicks, label, calibration }
    },
  }
}
