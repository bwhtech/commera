<script setup>
import { computed, ref, watch } from 'vue'
import { Badge, Button, Dialog, Skeleton } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import { runCountLabel, runStatusLabel, runStatusTheme } from '../../data/automations'
import { useAdminRead } from '../../data/api'
import { shortDateTime } from '../../data/format'
import { __ } from '../../data/translation'

const PAGE_SIZE = 20

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  automation: { type: Object, default: null },
})

const page = ref(1)

const runsRequest = useAdminRead('automations.get_automation_runs', {
  immediate: false,
  quiet: true,
  params: () => ({
    automation: props.automation?.name,
    start: (page.value - 1) * PAGE_SIZE,
    page_length: PAGE_SIZE,
  }),
})

const isCurrentFlow = computed(
  () => Boolean(props.automation?.name) && runsRequest.data?.automation === props.automation.name,
)
const runs = computed(() => (isCurrentFlow.value ? (runsRequest.data?.runs ?? []) : []))
const total = computed(() => (isCurrentFlow.value ? Number(runsRequest.data?.total ?? 0) : 0))
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const dialogTitle = computed(() =>
  props.automation?.title ? __('Runs — {0}', [props.automation.title]) : __('Automation runs'),
)

watch(
  () => [open.value, props.automation?.name],
  ([isOpen, name]) => {
    if (!isOpen || !name) return
    page.value = 1
    runsRequest.reload()
  },
  { immediate: true },
)

function goToPage(next) {
  if (next < 1 || next > totalPages.value || next === page.value) return
  page.value = next
  runsRequest.reload()
}
</script>

<template>
  <Dialog v-model:open="open" :title="dialogTitle" size="xl">
    <div class="flex flex-col gap-3">
      <div class="flex items-center justify-between gap-2">
        <p class="text-sm text-ink-gray-6">
          {{ isCurrentFlow ? runCountLabel(total) : __('Recent executions for this workflow.') }}
        </p>
        <Button
          variant="ghost"
          theme="gray"
          size="sm"
          icon-left="lucide-refresh-cw"
          :label="__('Refresh')"
          :loading="runsRequest.loading"
          @click="runsRequest.reload()"
        />
      </div>

      <EmptyState
        v-if="runsRequest.error && !runs.length"
        compact
        icon="lucide-triangle-alert"
        :title="__('Could not load run history')"
        :description="__('Try refreshing to fetch the latest runs for this automation.')"
      >
        <Button variant="subtle" theme="gray" :label="__('Try again')" @click="runsRequest.reload()" />
      </EmptyState>

      <div v-else-if="runsRequest.loading && !runs.length" class="space-y-2 py-2">
        <Skeleton v-for="row in 4" :key="row" class="h-12 w-full rounded-4" />
      </div>

      <EmptyState
        v-else-if="!runs.length"
        compact
        icon="lucide-history"
        :title="__('No runs yet')"
        :description="__('Runs appear here once this automation triggers or finishes a test run.')"
      />

      <div v-else class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
        <div
          v-for="run in runs"
          :key="run.name"
          class="flex flex-col gap-1 px-3.5 py-2.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex min-w-0 items-center gap-2">
              <Badge
                :label="runStatusLabel(run.status)"
                :theme="runStatusTheme(run.status)"
                variant="subtle"
                size="sm"
              />
              <span v-if="run.reference_name" class="truncate text-sm-medium text-ink-gray-8" dir="auto">
                {{ run.reference_name }}
              </span>
              <span v-if="run.reference_doctype" class="truncate text-xs text-ink-gray-5">
                {{ run.reference_doctype }}
              </span>
            </div>
            <span class="shrink-0 text-xs tabular-nums text-ink-gray-5">
              {{ shortDateTime(run.started_at || run.creation) }}
            </span>
          </div>
          <p v-if="run.error_summary" class="text-sm text-ink-red-7" dir="auto">
            {{ run.error_summary }}
          </p>
        </div>
      </div>

      <div v-if="totalPages > 1" class="flex items-center justify-between pt-1">
        <span class="text-xs tabular-nums text-ink-gray-5">
          {{ __('Page {0} of {1}', [page, totalPages]) }}
        </span>
        <div class="flex items-center gap-2">
          <Button
            variant="subtle"
            theme="gray"
            size="sm"
            :label="__('Previous')"
            :disabled="page <= 1 || runsRequest.loading"
            @click="goToPage(page - 1)"
          />
          <Button
            variant="subtle"
            theme="gray"
            size="sm"
            :label="__('Next')"
            :disabled="page >= totalPages || runsRequest.loading"
            @click="goToPage(page + 1)"
          />
        </div>
      </div>
    </div>
  </Dialog>
</template>
