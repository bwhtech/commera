<script setup>
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { Badge, Button, Skeleton, TabButtons } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import ListPagination from '../../ListPagination.vue'
import StatusBadge from '../../StatusBadge.vue'
import PluginReadError from './PluginReadError.vue'
import { useAdminRead, useSettledError } from '../../../data/api'
import { eventLabel, statusKey, timeLabel, useDeliveryRetry } from '../../../data/pluginEvents'
import { __ } from '../../../data/translation'
import { orderRoute } from '../../../ia/routes'
import { focusIfLost } from '../../../utils/focus'

const props = defineProps({
  // One row of plugins.get_plugins.
  plugin: { type: Object, required: true },
})

const emit = defineEmits(['retried'])

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Failed'), value: 'Failed' },
]

const status = ref(props.plugin.failed_deliveries ? 'Failed' : 'all')
const isFailedOnly = computed(() => status.value === 'Failed')
const page = ref(1)
const pageSize = ref(20)

const request = useAdminRead('plugins.get_plugin_deliveries', {
  params: () => ({
    app: props.plugin.app,
    status: isFailedOnly.value ? 'Failed' : undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  immediate: false,
  quiet: true,
})
const error = useSettledError(request)
const rows = computed(() => request.data?.rows ?? [])
const hasNone = computed(() => !error.value && !isFailedOnly.value && request.data?.total === 0)
// There is nothing to filter until a first read works. A later error keeps the filter, and its focus.
const hasLoaded = ref(false)
const showsFilter = computed(() => hasLoaded.value && !hasNone.value)
watch(
  () => request.data,
  (data) => data && (hasLoaded.value = true),
)

watch([status, pageSize], () => (page.value = 1))
watch([status, page, pageSize], () => request.reload(), { immediate: true })

const section = useTemplateRef('section')
let retriedIndex = 0
const { retrying, retry } = useDeliveryRetry(async () => {
  emit('retried')
  await request.reload()
  await nextTick()
  focusAfterRetry()
})

function retryRow(row, index) {
  if (retrying.value) return
  retriedIndex = index
  retry(row.delivery, row.app, [row.delivery])
}

// A retried delivery loses its button, so focus moves to the next one, or to the heading.
function focusAfterRetry() {
  if (!section.value) return
  const nextRows = [...section.value.querySelectorAll('li')].slice(retriedIndex)
  const nextButton = nextRows.map((row) => row.querySelector('button')).find(Boolean)
  focusIfLost(section.value, nextButton ?? section.value.querySelector('h3'))
}
</script>

<template>
  <section ref="section">
    <div class="flex min-h-7 flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <h3 tabindex="-1" class="text-base font-semibold text-ink-gray-8">{{ __('Recent deliveries') }}</h3>
        <Badge v-if="plugin.failed_deliveries && !error" theme="red" variant="subtle" :label="__('{0} failed', [plugin.failed_deliveries])" />
      </div>
      <TabButtons v-if="showsFilter" v-model="status" size="sm" :options="TABS" :aria-label="__('Which deliveries to show')" />
    </div>
    <p class="mt-1 text-p-base text-ink-gray-6">{{ __('What Commera told this plugin about your store.') }}</p>

    <PluginReadError v-if="error" :request="request" :error="error" :title="__('Deliveries could not be loaded')" />

    <div v-else-if="!request.data" class="mt-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1" aria-hidden="true">
      <div v-for="row in 3" :key="row" class="flex items-center gap-3 py-2.5">
        <div class="min-w-0 flex-1">
          <Skeleton class="h-4 w-24 rounded-4" />
          <Skeleton class="mt-1.5 h-3.5 w-44 max-w-full rounded-4" />
        </div>
      </div>
    </div>

    <EmptyState
      v-else-if="!rows.length"
      compact
      :icon="isFailedOnly ? 'lucide-circle-check' : 'lucide-send'"
      :title="isFailedOnly ? __('No failed deliveries') : __('No deliveries yet')"
      :description="isFailedOnly ? '' : __('Changes in your store show up here.')"
    />

    <template v-else>
      <ul class="mt-3 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
        <li v-for="(row, index) in rows" :key="row.delivery" class="flex items-center gap-3 py-2.5">
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-x-2 gap-y-1">
              <p class="text-base text-ink-gray-8">{{ eventLabel(row.event) }}</p>
              <!-- Every row of the Failed tab failed, so the badge says nothing there. -->
              <StatusBadge v-if="!isFailedOnly" :status="statusKey(row)" />
            </div>
            <p class="mt-1 flex flex-wrap gap-x-1.5 text-sm text-ink-gray-6">
              <router-link
                v-if="row.reference_doctype === 'Sales Order'"
                :to="orderRoute(row.reference_name)"
                class="break-all font-medium text-ink-gray-7 hover:underline"
              >
                {{ row.reference_name }}
              </router-link>
              <span v-else class="break-all">{{ row.reference_name }}</span>
              <span>{{ timeLabel(row) }}</span>
            </p>
          </div>
          <!-- Not :loading or :disabled, which drop the button's focus. -->
          <Button
            v-if="row.status === 'Failed' && row.can_retry"
            class="touch-target shrink-0"
            size="sm"
            :label="retrying === row.delivery ? __('Retrying…') : __('Retry')"
            icon-left="lucide-rotate-cw"
            :aria-disabled="Boolean(retrying)"
            @click="retryRow(row, index)"
          />
        </li>
      </ul>
      <ListPagination v-model:page="page" v-model:page-size="pageSize" :total="request.data.total" />
    </template>
  </section>
</template>
