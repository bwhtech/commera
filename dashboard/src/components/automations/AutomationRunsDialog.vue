<script setup>
import { computed, ref, watch } from 'vue'
import { Badge, Button, Skeleton, toast } from 'frappe-ui'
import DialogShell from '../DialogShell.vue'
import EmptyState from '../EmptyState.vue'
import {
  doctypeLabel,
  runCountLabel,
  runRecordRoute,
  runStatusLabel,
  runStatusTheme,
} from '../../data/automations'
import { useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { shortDateTime } from '../../data/format'
import { __ } from '../../data/translation'

const PAGE_SIZE = 20

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  automation: { type: Object, default: null },
})

const shell = ref(null)
const page = ref(1)
const loadedPage = ref(1)

const runsRequest = useAdminRead('automations.get_automation_runs', {
  immediate: false,
  quiet: true,
  params: () => ({
    automation: props.automation?.name,
    start: (page.value - 1) * PAGE_SIZE,
    page_length: PAGE_SIZE,
  }),
  onSuccess: () => {
    loadedPage.value = page.value
  },
  onError: (error) => {
    page.value = loadedPage.value
    // Initial empty errors render inline; refresh and paging errors surface via toast over existing rows.
    if (runs.value.length) toast.error(errorMessage(error))
  },
})

const isCurrentFlow = computed(
  () => Boolean(props.automation?.name) && runsRequest.data?.automation === props.automation.name,
)
const runs = computed(() => (isCurrentFlow.value ? (runsRequest.data?.runs ?? []) : []))
const total = computed(() => (isCurrentFlow.value ? Number(runsRequest.data?.total ?? 0) : 0))
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)))
const showDoctypeColumn = computed(() => {
  const flowDoctype = props.automation?.document_type
  return runs.value.some((run) => run.reference_doctype && run.reference_doctype !== flowDoctype)
})
const dialogTitle = computed(() =>
  props.automation?.title ? __('Runs: {0}', [props.automation.title]) : __('Automation runs'),
)

watch(
  () => [open.value, props.automation?.name],
  ([isOpen, name]) => {
    if (!isOpen || !name) return
    page.value = 1
    loadedPage.value = 1
    runsRequest.reload()
  },
  { immediate: true },
)

function goToPage(next) {
  if (next < 1 || next > totalPages.value || next === page.value) return
  page.value = next
  shell.value?.scrollToTop()
  runsRequest.reload()
}
</script>

<template>
  <DialogShell ref="shell" v-model:open="open" :title="dialogTitle" size="xl" position="top" close-button="always">
    <div class="flex flex-col gap-3 sm:min-h-[13rem]">
      <div v-if="!runsRequest.error || runs.length" class="flex items-center justify-between gap-2">
        <Skeleton v-if="!isCurrentFlow && runsRequest.loading" class="h-4 w-16 rounded-3" />
        <p v-else class="text-sm tabular-nums text-ink-gray-6">
          {{ runCountLabel(total) }}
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

      <div
        v-if="runsRequest.error && !runs.length"
        class="flex flex-1 items-center justify-center"
      >
        <EmptyState
          compact
          icon="lucide-triangle-alert"
          :title="__('Could not load run history')"
          :description="__('Try again to fetch the latest runs for this automation.')"
        >
          <template #actions>
            <Button
              class="mt-2"
              variant="subtle"
              theme="gray"
              :label="__('Try again')"
              :loading="runsRequest.loading"
              @click="runsRequest.reload()"
            />
          </template>
        </EmptyState>
      </div>

      <div
        v-else-if="runsRequest.loading && !runs.length"
        class="divide-y divide-outline-gray-1 rounded-6 border border-outline-gray-2 bg-surface-elevation-2"
        role="status"
        :aria-label="__('Loading run history')"
      >
        <div
          v-for="row in 4"
          :key="row"
          class="flex items-center justify-between gap-3 px-3.5 py-2.5"
        >
          <div class="flex items-center gap-2.5">
            <span class="flex min-w-[5.25rem] shrink-0 items-center">
              <Skeleton class="h-5 w-16 rounded-full" />
            </span>
            <Skeleton class="h-4 w-28 rounded-3" />
          </div>
          <Skeleton class="h-3.5 w-20 rounded-3" />
        </div>
      </div>

      <div
        v-else-if="!runs.length"
        class="flex flex-1 items-center justify-center"
      >
        <EmptyState
          compact
          icon="lucide-history"
          :title="__('No runs yet')"
          :description="__('Runs appear here once this automation triggers or finishes a test run.')"
        />
      </div>

      <div v-else class="divide-y divide-outline-gray-1 rounded-6 border border-outline-gray-2 bg-surface-elevation-2">
        <div
          v-for="run in runs"
          :key="run.name"
          class="flex flex-col gap-1 px-3.5 py-2.5"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div class="flex min-w-0 items-center gap-2.5">
              <span class="flex min-w-[5.25rem] shrink-0 items-center">
                <Badge
                  :label="runStatusLabel(run.status)"
                  :theme="runStatusTheme(run.status)"
                  variant="subtle"
                  size="sm"
                />
              </span>
              <RouterLink
                v-if="runRecordRoute(run)"
                :to="runRecordRoute(run)"
                class="truncate text-sm-medium text-ink-gray-8 underline decoration-outline-gray-3 underline-offset-2 can-hover:hover:decoration-ink-gray-7 focus-visible:outline focus-visible:outline-2 focus-visible:outline-ink-gray-8"
                dir="auto"
                @click="open = false"
              >
                {{ run.reference_name }}
              </RouterLink>
              <span v-else-if="run.reference_name" class="truncate text-sm-medium text-ink-gray-8" dir="auto">
                {{ run.reference_name }}
              </span>
              <span
                v-if="showDoctypeColumn && run.reference_doctype"
                class="truncate text-xs text-ink-gray-6"
              >
                {{ doctypeLabel(run.reference_doctype) }}
              </span>
            </div>
            <span class="ms-auto shrink-0 text-xs tabular-nums text-ink-gray-6">
              {{ shortDateTime(run.started_at || run.creation) }}
            </span>
          </div>
          <p v-if="run.error_summary" class="text-sm text-ink-red-7" dir="auto">
            {{ run.error_summary }}
          </p>
        </div>
      </div>

      <div v-if="totalPages > 1" class="flex items-center justify-between pt-1">
        <span class="text-xs tabular-nums text-ink-gray-6">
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
  </DialogShell>
</template>
