// Sequential writes keep one shared request from aborting the next; refusals are collected instead of
// stopping half way. `write` resolves to anything but `false` on success and rejects/returns `false` on refusal.
export async function runEach(items, write) {
  const done = []
  const failed = []
  for (const item of items) {
    try {
      if ((await write(item)) === false) failed.push({ item, error: null })
      else done.push(item)
    } catch (error) {
      failed.push({ item, error })
    }
  }
  return { done, failed }
}

// "3 orders marked fulfilled" or "2 of 3 orders marked fulfilled. 1 failed: <reason>". The caller writes
// both sentences whole, `all(total)` and `some(done, total, failed)`, so each translates as one string.
export function bulkSummary({ done, failed }, sentences, reasonFor = (error) => error?.message) {
  const total = done.length + failed.length
  if (!failed.length) return sentences.all(total)
  const reason = failed.map(({ error }) => error && reasonFor(error)).find(Boolean)
  const head = sentences.some(done.length, total, failed.length)
  return reason ? `${head}: ${reason}` : head
}

// Group failed items by distinct reason so a bulk error names which items failed and why.
export function bulkFailureDetail(
  failed,
  reasonFor = (error) => error?.message,
  labelFor = (item) => (typeof item === 'string' || typeof item === 'number' ? String(item) : ''),
) {
  if (!failed?.length) return ''
  const byReason = new Map()
  for (const { item, error } of failed) {
    const reason = (error && reasonFor(error)) || ''
    const label = labelFor(item)
    if (!byReason.has(reason)) byReason.set(reason, [])
    if (label) byReason.get(reason).push(label)
  }
  const parts = []
  for (const [reason, labels] of byReason) {
    const shown = labels.length > 3 ? `${labels.slice(0, 3).join(', ')} +${labels.length - 3}` : labels.join(', ')
    if (shown && reason) parts.push(`${shown}: ${reason}`)
    else if (reason) parts.push(reason)
    else if (shown) parts.push(shown)
  }
  return parts.join(' · ')
}
