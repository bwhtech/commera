<script setup>
import { computed, ref } from 'vue'
import { Tooltip } from 'frappe-ui'
import ReportRangePicker from './ReportRangePicker.vue'
import SkeletonText from './SkeletonText.vue'
import { useAdminRead } from '../data/api'
import { refundShare, reportParams } from '../data/analytics'
import { formatter, money } from '../data/format'
import { __ } from '../data/translation'

// Insights does not tell its host which period is picked, so this card has a range of its own.
const range = ref('Last 30 days')
const request = useAdminRead('analytics.get_revenue_report', { params: () => reportParams(range.value), refetch: true })

const stats = computed(() => request.data?.stats)
const share = computed(() => refundShare(stats.value))
const note = __('Counted on the day of the order, not the day of the refund.')
</script>

<template>
  <section class="flex items-center justify-between gap-4 rounded-5 border border-outline-gray-1 px-4 py-3">
    <div class="min-w-0">
      <div class="flex items-center gap-1.5 text-sm text-ink-gray-5">
        <h2>{{ __('Refunds') }}</h2>
        <Tooltip :text="note">
          <button type="button" class="grid rounded-4" :aria-label="note">
            <span class="lucide-info size-3" aria-hidden="true" />
          </button>
        </Tooltip>
      </div>
      <SkeletonText v-if="!stats && !request.error" class="mt-1 w-40 text-xl" />
      <p v-else class="mt-1 text-xl text-ink-gray-9 tabular-nums">
        <template v-if="stats">
          {{ money(stats.refunds.value) }}
          <span class="text-sm text-ink-gray-5">{{ __('{0}% of sales', [formatter.number(share, Number.isInteger(share) ? 0 : 1)]) }}</span>
        </template>
        <template v-else>—</template>
      </p>
    </div>
    <ReportRangePicker v-model="range" class="shrink-0" />
  </section>
</template>
