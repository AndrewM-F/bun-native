/** Isolated loopback control for the externally observed input scenario. */
export function inputControl(nonce: string, calibration: boolean) {
  if (!nonce) throw new Error('Input control requires a nonce')
  let clicks = 0
  let label = calibration ? 'Clicked' : 'Initial'
  let ready = false
  let finished = false
  return {
    ready(token: string | null, value: string) {
      if (token !== nonce || ready || finished || value !== label) return false
      ready = true
      return true
    },
    status(token: string | null) {
      if (token !== nonce) return undefined
      return { ready, clicks, label, finished }
    },
    click(token: string | null, next: string) {
      if (token !== nonce || !ready || finished || next !== 'Clicked') return false
      clicks++
      label = next
      return true
    },
    finish(token: string | null) {
      if (
        token !== nonce ||
        !ready ||
        finished ||
        clicks !== (calibration ? 0 : 1) ||
        label !== 'Clicked'
      )
        return undefined
      finished = true
      return { clicks, label, calibration }
    },
  }
}
