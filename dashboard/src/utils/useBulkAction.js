import { ref } from 'vue'
import { toast } from 'frappe-ui'
import { errorMessage } from '../data/errors'
import { bulkFailureDetail, bulkSummary, runEach } from './runEach'

// One bulk action runs at a time so overlapping clicks cannot abort a shared request.
// Pass a `quiet` write action so refusals collapse into one summary toast instead of N toasts.
export function useBulkAction() {
  const running = ref(null)

  async function run(label, items, write, { sentences, after, itemLabel }) {
    if (running.value || !items.length) return null
    running.value = label
    try {
      const result = await runEach(items, write)
      if (result.failed.length) {
        const total = result.done.length + result.failed.length
        const title = sentences.some(result.done.length, total, result.failed.length)
        const description = bulkFailureDetail(result.failed, (error) => errorMessage(error), itemLabel)
        toast.error(title, description ? { description } : undefined)
      } else {
        toast.success(bulkSummary(result, sentences, (error) => errorMessage(error)))
      }
      // Reloaded whatever happened: the writes before a refusal landed.
      await after?.(result)
      return result
    } finally {
      running.value = null
    }
  }

  return { running, run }
}
