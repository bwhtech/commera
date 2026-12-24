// Only the newest ticket may write its answer: two different calls do not abort each other, so
// the last to land would otherwise win. `cancel()` retires every ticket when a screen moves on.
export function createSequence() {
  let latest = 0
  return {
    next: () => ++latest,
    // A write started on the current thing takes this, so its answer is dropped once the screen moves on.
    current: () => latest,
    isLatest: (ticket) => ticket === latest,
    cancel: () => {
      latest += 1
    },
  }
}

// Callers that arrive while `run` is in flight share its promise: a second read of one shared
// request would abort the first, which would then report the abort as a failure.
export function singleFlight(run) {
  let inFlight = null
  return () => {
    inFlight ??= Promise.resolve(run()).finally(() => {
      inFlight = null
    })
    return inFlight
  }
}

// Writes through one shared request run one after another: `useCall` aborts the request in
// flight when it starts again, and the server may still apply the write it aborted.
export function createWriteQueue() {
  let tail = Promise.resolve()
  return (write) => {
    const result = tail.then(write)
    tail = result.catch(() => {})
    return result
  }
}
