<script setup>
import { computed } from 'vue'
import { Alert } from 'frappe-ui'
import { useDeliveryRetry } from '../data/pluginEvents'
import { __ } from '../data/translation'

const props = defineProps({
  failures: { type: Array, default: () => [] },
})

const emit = defineEmits(['retried'])

// The rows carry the app's title, not its module name, so they group by what the owner reads.
const failuresByApp = computed(() => {
  const groups = new Map()
  for (const row of props.failures) groups.set(row.app, [...(groups.get(row.app) ?? []), row])
  return [...groups.entries()].map(([app, rows]) => ({ app, rows }))
})

const { retrying: retryingApp, retry: retryDeliveries } = useDeliveryRetry(() => emit('retried'))

// Oldest first, so the app hears about the order in the order things happened to it.
function retry(failure) {
  const rows = [...failure.rows].sort((left, right) => String(left.creation).localeCompare(String(right.creation)))
  return retryDeliveries(failure.app, failure.app, rows.map((row) => row.delivery))
}

function canRetry(failure) {
  return failure.rows.some((row) => row.can_retry)
}

function retryAlertAction(failure) {
  if (!canRetry(failure)) return undefined
  return {
    label: failure.rows.length === 1 ? __('Resend update') : __('Resend updates'),
    iconLeft: 'lucide-rotate-cw',
    loading: retryingApp.value === failure.app,
    disabled: Boolean(retryingApp.value),
    onClick: () => retry(failure),
  }
}

function description(failure) {
  const count = failure.rows.length
  const latestReason = failure.rows.map((row) => row.error?.trim()).find(Boolean)
  const base = canRetry(failure)
    ? count === 1
      ? __('1 order update failed to deliver.')
      : __('{0} order updates failed to deliver.', [count])
    : count === 1
      ? __('1 order update failed to deliver. Ask a site admin to resend it.')
      : __('{0} order updates failed to deliver. Ask a site admin to resend them.', [count])
  return latestReason ? `${base} ${latestReason}` : base
}
</script>

<template>
  <div v-if="failuresByApp.length" class="space-y-2">
    <Alert
      v-for="failure in failuresByApp"
      :key="failure.app"
      theme="red"
      :title="__('{0} could not process this order', [failure.app])"
      :description="description(failure)"
      :primary-action="retryAlertAction(failure)"
    />
  </div>
</template>
