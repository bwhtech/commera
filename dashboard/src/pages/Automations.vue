<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button, Dropdown, Switch, Tooltip, toast } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ResourceList from '../components/list/ResourceList.vue'
import AutomationRunsDialog from '../components/automations/AutomationRunsDialog.vue'
import AutomationTemplateDialog from '../components/automations/AutomationTemplateDialog.vue'
import {
  DOCTYPE_FILTER_OPTIONS,
  TRIGGER_FILTER_OPTIONS,
  TRIGGER_LABELS,
  automationActions,
  automationMetaLine,
  doctypeLabel,
  runCountLabel,
  runStatusLabel,
  runStatusTheme,
} from '../data/automations'
import { shortDate } from '../data/format'
import { __ } from '../data/translation'
import { useResourceList } from '../data/useResourceList'
import { ia } from '../ia/store'
import { askConfirm } from '../utils/confirmDialog'
import { useCreateQuery } from '../utils/useCreateQuery'
import { createWriteQueue } from '../utils/sequence'

const router = useRouter()

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Enabled'), value: 'enabled', counted: true },
  { label: __('Disabled'), value: 'disabled', counted: true },
  { label: __('Paused'), value: 'paused', counted: true },
]

const EMPTY_TABS = {
  enabled: {
    title: __('No enabled automations'),
    description: __('Turn on an automation to run it when store events happen.'),
  },
  disabled: {
    title: __('No disabled automations'),
    description: __('Automations you turn off show up here.'),
  },
  paused: {
    title: __('No paused automations'),
    description: __('Automations paused automatically after errors show up here.'),
  },
}

const SORT_CHOICES = [
  { key: 'modified', direction: 'desc', label: __('Recently updated') },
  { key: 'created', direction: 'desc', label: __('Newest') },
  { key: 'title', direction: 'asc', label: __('Title, A to Z') },
]

// Filters show translated merchant labels; server matches the stored English values.
const DOCTYPE_LABEL_TO_VALUE = Object.fromEntries(
  DOCTYPE_FILTER_OPTIONS.map((value) => [doctypeLabel(value), value]),
)
const TRIGGER_LABEL_TO_VALUE = Object.fromEntries(
  TRIGGER_FILTER_OPTIONS.map((value) => [TRIGGER_LABELS[value] ?? value, value]),
)

const FILTER_FIELDS = [
  {
    fieldname: 'document_type',
    label: __('Applies to'),
    fieldtype: 'Select',
    options: DOCTYPE_FILTER_OPTIONS.map((value) => doctypeLabel(value)).join('\n'),
  },
  {
    fieldname: 'trigger_type',
    label: __('Trigger'),
    fieldtype: 'Select',
    options: TRIGGER_FILTER_OPTIONS.map((value) => TRIGGER_LABELS[value] ?? value).join('\n'),
  },
]

function toServerConditions(filters) {
  return filters.map(([fieldname, operator, value]) => {
    if (operator === 'is') return [fieldname, operator, value]
    const lookup =
      fieldname === 'document_type'
        ? DOCTYPE_LABEL_TO_VALUE
        : fieldname === 'trigger_type'
          ? TRIGGER_LABEL_TO_VALUE
          : null
    if (!lookup) return [fieldname, operator, value]
    const toValue = (label) => lookup[label] ?? label
    return [fieldname, operator, Array.isArray(value) ? value.map(toValue) : toValue(value)]
  })
}

const columns = [
  {
    key: 'automation',
    label: __('Automation'),
    width: { base: 'minmax(0,1fr)', sm: 'minmax(16rem,1fr)' },
    sortKey: 'title',
  },
  { key: 'runs', label: __('Runs'), width: '11rem', hideBelow: 'sm' },
  { key: 'updated', label: __('Updated'), width: '7.5rem', hideBelow: 'lg', align: 'end', sortKey: 'modified' },
  { key: 'enabled', label: __('Enabled'), width: { base: 'auto', sm: '5.5rem' }, align: 'end' },
  { key: 'actions', label: '', width: { base: '2rem', sm: '2.5rem' }, align: 'end' },
]

const list = useResourceList({
  endpoint: 'automations.get_automations',
  rowsKey: 'automations',
  rowKey: 'name',
  tabs: TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: {
    searchAll: (q) => __('No automations match "{0}"', [q]),
    searchInTab: (q, tabLabel) => __('No automations match "{0}" in {1}', [q, tabLabel]),
    filters: __('No automations match these filters'),
  },
  defaultSort: { key: 'modified', direction: 'desc' },
  ascSortKeys: ['title'],
  filterFields: FILTER_FIELDS,
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, filters }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    conditions: filters.length ? JSON.stringify(toServerConditions(filters)) : undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const toggling = reactive({})
const creating = ref(false)
const runsTarget = ref(null)
const runsOpen = ref(false)

useCreateQuery(() => (creating.value = true))

const automationRoute = (item) => ({ name: 'AutomationEditor', params: { id: item.name } })

function createAutomation() {
  creating.value = true
}

function openRuns(item) {
  runsTarget.value = item
  runsOpen.value = true
}

// Switches on different rows share one request, so their writes wait their turn.
const queueWrite = createWriteQueue()

async function toggleEnabled(item, nextEnabled) {
  if (toggling[item.name]) return
  toggling[item.name] = true
  let updated
  try {
    updated = await queueWrite(() =>
      automationActions.call('set_automation_enabled', { name: item.name, enabled: nextEnabled ? 1 : 0 }),
    )
  } finally {
    toggling[item.name] = false
  }
  if (!updated) return
  toast.success(
    nextEnabled
      ? __('"{0}" enabled', [item.title])
      : __('"{0}" disabled. Runs already waiting will still finish.', [item.title]),
  )
  list.reload()
}

async function deleteAutomation(item) {
  const confirmed = await askConfirm({
    title: __('Delete "{0}"?', [item.title]),
    message: item.is_abandoned_checkout_default
      ? __('This removes the abandoned checkout recovery automation. You can recreate it anytime by turning recovery back on in Checkout settings.')
      : __('This automation and its steps will be permanently removed.'),
    confirmLabel: __('Delete automation'),
    cancelLabel: __('Cancel'),
  })
  if (!confirmed) return
  const deleted = await automationActions.call('delete_automation', { name: item.name })
  if (!deleted) return
  toast.success(__('"{0}" deleted', [item.title]))
  list.reload()
}

function rowActions(item) {
  const actions = [
    {
      label: __('Edit'),
      icon: 'lucide-workflow',
      onClick: () => router.push(automationRoute(item)),
    },
    {
      label: __('View runs'),
      icon: 'lucide-history',
      onClick: () => openRuns(item),
    },
  ]
  if (!item.run_count) {
    actions.push({
      label: __('Delete'),
      icon: 'lucide-trash-2',
      theme: 'red',
      onClick: () => deleteAutomation(item),
    })
  }
  return actions
}
</script>

<template>
  <AppPageHeader :title="__('Automations')">
    <template #actions>
      <Button
        :label="__('New automation')"
        variant="solid"
        theme="gray"
        icon-left="lucide-plus"
        @click="createAutomation"
      />
    </template>
  </AppPageHeader>

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="automationRoute"
      :row-height="{ desktop: Math.max(ia.density, 56) }"
      list-class="sm:min-w-[44rem] lg:min-w-[52rem]"
      :search-placeholder="__('Search automations')"
      :search-all-label="__('Search all automations')"
      :error-title="__('Could not load automations')"
      filter-doctype="Automation Flow"
      :sort-choices="SORT_CHOICES"
      empty-icon="lucide-workflow"
      :empty-title="__('No automations yet')"
      :empty-description="__('Build visual workflows that react to abandoned checkouts, orders, reviews, and other store events.')"
    >
      <template #header-actions>
        <span class="sr-only">{{ __('Actions') }}</span>
      </template>

      <template #row="{ item, keyboardRow }">
        <!-- Stretched link opens the builder; interactive cells sit at z-10 so clicks stay local. -->
        <ListRow
          :value="item.name"
          class="relative cursor-pointer py-2.5 transition-colors duration-150 ease-out-strong active:bg-surface-gray-2 motion-reduce:transition-none sm:rounded-5 sm:py-0 can-hover:hover:bg-surface-gray-1"
          :data-keyboard-row="keyboardRow"
        >
          <ListCell>
            <div class="min-w-0">
              <RouterLink
                :to="automationRoute(item)"
                class="block min-w-0 focus-visible:outline-none after:absolute after:inset-0 after:z-0 focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ink-gray-8 sm:after:rounded-5"
                :title="item.title"
              >
                <span class="flex min-w-0 items-center gap-2">
                  <span class="max-sm:line-clamp-2 text-base-medium text-ink-gray-8 sm:truncate" dir="auto">
                    {{ item.title }}
                  </span>
                  <Tooltip v-if="item.disabled_reason" :text="item.disabled_reason">
                    <Badge
                      class="relative z-10 shrink-0"
                      :label="__('Paused')"
                      theme="amber"
                      variant="subtle"
                      size="sm"
                    />
                  </Tooltip>
                </span>
                <span class="mt-0.5 block truncate text-sm tabular-nums text-ink-gray-6">
                  {{ automationMetaLine(item) }}
                </span>
              </RouterLink>
              <button
                v-if="item.run_count"
                type="button"
                class="relative z-10 -ms-1.5 mt-0.5 inline-flex items-center gap-1.5 rounded-4 px-1.5 py-1.5 text-start transition-[background-color,transform] duration-150 ease-out-strong before:absolute before:-bottom-3 before:-inset-x-1 before:top-0 before:content-[''] active:scale-[0.98] active:bg-surface-gray-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-ink-gray-8 motion-reduce:transition-none motion-reduce:active:scale-100 sm:hidden"
                :aria-label="__('View runs for {0}', [item.title])"
                @click="openRuns(item)"
              >
                <Badge
                  v-if="item.last_run_status"
                  :label="runStatusLabel(item.last_run_status)"
                  :theme="runStatusTheme(item.last_run_status)"
                  variant="subtle"
                  size="sm"
                />
                <span class="text-xs tabular-nums text-ink-gray-6">
                  {{ runCountLabel(item.run_count) }}
                </span>
                <span class="lucide-chevron-right size-3 text-ink-gray-5 rtl:-scale-x-100" aria-hidden="true" />
              </button>
            </div>
          </ListCell>

          <ListCell class="relative z-10 max-sm:hidden">
            <button
              type="button"
              class="-ms-1.5 inline-flex max-w-full items-center gap-2 rounded-4 px-1.5 py-1 text-start transition-[background-color,transform] duration-150 ease-out-strong can-hover:hover:bg-surface-gray-2 active:scale-[0.97] active:bg-surface-gray-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-ink-gray-8 motion-reduce:transition-none motion-reduce:active:scale-100"
              :aria-label="__('View runs for {0}', [item.title])"
              @click="openRuns(item)"
            >
              <Badge
                v-if="item.run_count && item.last_run_status"
                :label="runStatusLabel(item.last_run_status)"
                :theme="runStatusTheme(item.last_run_status)"
                variant="subtle"
                size="sm"
              />
              <span
                class="truncate text-sm tabular-nums"
                :class="item.run_count ? 'text-ink-gray-7' : 'text-ink-gray-6'"
              >
                {{ runCountLabel(item.run_count) }}
              </span>
            </button>
          </ListCell>

          <ListCell class="max-lg:hidden justify-end text-end">
            <span class="text-sm tabular-nums text-ink-gray-6">{{ shortDate(item.modified) }}</span>
          </ListCell>

          <ListCell class="relative z-10 justify-end">
            <Switch
              size="sm"
              :model-value="Boolean(item.enabled)"
              :disabled="Boolean(toggling[item.name])"
              :aria-label="__('Enable {0}', [item.title])"
              @update:model-value="toggleEnabled(item, $event)"
            />
          </ListCell>

          <ListCell class="relative z-10 justify-end">
            <Dropdown :options="rowActions(item)" align="end">
              <Button
                icon="lucide-ellipsis"
                variant="ghost"
                :aria-label="__('More actions for {0}', [item.title])"
              />
            </Dropdown>
          </ListCell>
        </ListRow>
      </template>

      <template #empty-actions>
        <Button variant="subtle" theme="gray" :label="__('New automation')" @click="createAutomation" />
      </template>
    </ResourceList>
  </PageBody>

  <AutomationTemplateDialog v-model:open="creating" />

  <AutomationRunsDialog
    v-if="runsTarget"
    :key="runsTarget.name"
    v-model:open="runsOpen"
    :automation="runsTarget"
  />
</template>
